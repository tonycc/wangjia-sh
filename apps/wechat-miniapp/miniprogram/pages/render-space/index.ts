// 逐空间渲染效果页:底部空间 chips,点某空间 → 渲染该空间(单场景 job)→ 内联轮询 → 展示效果图。
// 每空间独立 job/状态;一次只渲一个(逐个)。数据源 getStructureLayout,room_id 与后端场景一致。
// plan/style 沿用现有模式走 storage(getSelectedPlan/Style),仅 snapshotId 走 URL。
import type { FloorPlanSearchResult, StyleTemplate } from "../../services/api";
import {
  createIdempotencyKey,
  createRenderJob,
  getErrorMessage,
  getRenderJob,
  getSelectedPlan,
  getSelectedStyleTemplate,
  getStructureLayout,
} from "../../services/api";
import { env } from "../../config/env";
import { isRenderJobFailed, isRenderJobResultReady } from "../../models/render";

const MIN_ROOM_AREA_SQM = 2; // 碎片房间(<2㎡)不进可渲染列表

type SpaceState = "idle" | "rendering" | "done" | "failed";

interface SpaceItem {
  roomId: string;
  label: string;
  areaText: string;
  state: SpaceState;
  imageUrl: string;
}

type RenderJobResult = Awaited<ReturnType<typeof getRenderJob>>;

// 房间局部多边形(mm)→ 面积(㎡),shoelace
function polygonAreaSqm(polygon: number[][]): number {
  let area = 0;
  const n = polygon.length;
  for (let i = 0; i < n; i += 1) {
    const a = polygon[i];
    const b = polygon[(i + 1) % n];
    area += a[0] * b[1] - b[0] * a[1];
  }
  return Math.abs(area) / 2 / 1e6;
}

function firstImageUrl(job: RenderJobResult): string {
  for (const scene of job.scenes ?? []) {
    for (const asset of scene.assets ?? []) {
      if (asset.image_url && asset.image_url.startsWith("http")) {
        return asset.image_url;
      }
    }
  }
  return "";
}

Page({
  data: {
    loading: true,
    errorText: "",
    snapshotId: "",
    spaces: [] as SpaceItem[],
    active: null as SpaceItem | null,
    activeRoomId: "",
  },

  plan: null as FloorPlanSearchResult | null,
  style: null as StyleTemplate | null,
  pollingTimer: null as number | null,

  onLoad(query: Record<string, string | undefined>): void {
    const snapshotId = (query.snapshotId && decodeURIComponent(query.snapshotId)) || "";
    const plan = getSelectedPlan();
    const style = getSelectedStyleTemplate();
    if (!snapshotId || !plan || !style) {
      this.setData({ loading: false, errorText: "缺少渲染参数,请返回重新选择" });
      return;
    }
    this.plan = plan;
    this.style = style;
    this.setData({ snapshotId });
    void this.loadSpaces();
  },

  onUnload(): void {
    this.stopPolling();
  },

  async loadSpaces(): Promise<void> {
    this.setData({ loading: true, errorText: "" });
    try {
      const layout = await getStructureLayout(this.data.snapshotId);
      const spaces: SpaceItem[] = [];
      for (const room of layout.rooms ?? []) {
        const area = polygonAreaSqm((room.polygon ?? []) as number[][]);
        if (area < MIN_ROOM_AREA_SQM) {
          continue; // 碎片房间不列
        }
        spaces.push({
          roomId: room.room_id,
          label: room.room_label,
          areaText: `${area.toFixed(1)}㎡`,
          state: "idle",
          imageUrl: "",
        });
      }
      if (spaces.length === 0) {
        this.setData({ loading: false, errorText: "没有可渲染的空间" });
        return;
      }
      this.setData({ loading: false, spaces });
    } catch (error) {
      this.setData({ loading: false, errorText: getErrorMessage(error, "空间列表加载失败") });
    }
  },

  onTapSpace(e: WechatMiniprogram.TouchEvent): void {
    const roomId = String((e.currentTarget.dataset as { roomId: string }).roomId);
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    if (!space) {
      return;
    }
    // 切换大图展示到该空间
    this.setData({ active: space, activeRoomId: roomId });
    // 未渲/失败 → 发起渲染(逐个:已有空间在渲则拦)
    if (space.state === "idle" || space.state === "failed") {
      if (this.data.spaces.some((item) => item.state === "rendering")) {
        wx.showToast({ title: "请等当前空间渲染完成", icon: "none" });
        return;
      }
      void this.renderSpace(roomId);
    }
  },

  async renderSpace(roomId: string): Promise<void> {
    const plan = this.plan;
    const style = this.style;
    if (!plan || !style) {
      return;
    }
    this.updateSpace(roomId, { state: "rendering", imageUrl: "" });
    try {
      const job = await createRenderJob(
        {
          plan_id: plan.plan_id,
          style_template_id: style.id,
          structure_room_ids: [roomId],
        },
        { idempotencyKey: createIdempotencyKey(`render-space-${roomId}-${Date.now()}`) },
      );
      this.pollSpace(roomId, job.id);
    } catch (error) {
      this.updateSpace(roomId, { state: "failed" });
      wx.showToast({ title: getErrorMessage(error, "渲染发起失败"), icon: "none" });
    }
  },

  pollSpace(roomId: string, jobId: string): void {
    this.stopPolling();
    const tick = async (): Promise<void> => {
      let job: RenderJobResult;
      try {
        job = await getRenderJob(jobId);
      } catch {
        return; // 网络波动,下次轮询重试
      }
      if (isRenderJobResultReady(job.status)) {
        this.stopPolling();
        const url = firstImageUrl(job);
        this.updateSpace(roomId, url ? { state: "done", imageUrl: url } : { state: "failed" });
      } else if (isRenderJobFailed(job.status)) {
        this.stopPolling();
        this.updateSpace(roomId, { state: "failed" });
      }
    };
    void tick();
    this.pollingTimer = setInterval(() => void tick(), env.pollingIntervalMs);
  },

  updateSpace(roomId: string, patch: Partial<SpaceItem>): void {
    const spaces = this.data.spaces.map((item) =>
      item.roomId === roomId ? { ...item, ...patch } : item,
    );
    const active =
      this.data.activeRoomId === roomId && this.data.active
        ? { ...this.data.active, ...patch }
        : this.data.active;
    this.setData({ spaces, active });
  },

  stopPolling(): void {
    if (this.pollingTimer !== null) {
      clearInterval(this.pollingTimer);
      this.pollingTimer = null;
    }
  },
});
