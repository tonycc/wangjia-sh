// 逐空间渲染效果页(所见机位=出图机位):选空间 → 3D 体块预览 + 机位缩略图 →
// 选机位/单指微调视角 → 渲染,机位经 room_cameras 直达后端控制图相机 → 内联轮询 → 效果图。
// 每空间独立 job/状态;一次只渲一个。plan/style 走 storage,snapshotId 走 URL(既有约定)。
import type {
  FloorPlanSearchResult,
  StyleTemplate,
} from "../../services/api";
import {
  createFloorplanSnapshot,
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
import type { CameraPreset, OverviewCamera } from "../../lib/floorplan/camera-presets";
import { roomCameraPresets, roomOverviewCamera } from "../../lib/floorplan/camera-presets";
import type { ThreeFurnitureItem, ThreeSceneData } from "../../lib/floorplan/three-scene";
import { toThreeFurnitureItems, toThreeSceneData } from "../../lib/floorplan/three-scene";
import { runCompiledPreviewShadow } from "../../lib/gltf/compiled-preview-shadow";

const MIN_ROOM_AREA_SQM = 2; // 碎片房间(<2㎡)不进可渲染列表
const THUMB_RETRY_DELAY_MS = 500; // canvas 懒初始化未就绪时的缩略图重试间隔
const THUMB_MAX_ATTEMPTS = 6;

type SpaceState = "idle" | "rendering" | "done" | "failed";

interface SpaceItem {
  roomId: string;
  label: string;
  areaText: string;
  state: SpaceState;
  imageUrl: string;
  presets: CameraPreset[];
  overview: OverviewCamera | null; // 俯视全景机位(浏览大图默认取景)
  presetIndex: number; // 当前选中机位
  renderedPresetIndex: number; // 当前效果图对应的机位(-1=尚未出图);与 presetIndex 相等时展示效果图,否则展示该机位 3D 预览
  thumbs: string[]; // 与 presets 对齐的缩略图临时路径(空串=待生成)
}

type PresetView = { id: string; thumb: string };

type SpaceViewer = {
  renderFrame: () => void;
  snapshotView: (camera?: CameraPreset) => Promise<string>;
} | null;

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

// 终图=selected;candidate 是双模型链第一跳底图(留档),误取会把"体块风底图"
// 当效果图展示(2026-07-13 真机 bug:资产顺序不定,candidate 排前就被选中)
function firstImageUrl(job: RenderJobResult): string {
  let fallback = "";
  for (const scene of job.scenes ?? []) {
    for (const asset of scene.assets ?? []) {
      if (!asset.image_url || !asset.image_url.startsWith("http")) {
        continue;
      }
      if (asset.status === "selected") {
        return asset.image_url;
      }
      if (!fallback) {
        fallback = asset.image_url;
      }
    }
  }
  return fallback;
}

Page({
  data: {
    loading: true,
    errorText: "",
    snapshotId: "",
    spaces: [] as SpaceItem[],
    active: null as SpaceItem | null,
    activeRoomId: "",
    sceneData: null as ThreeSceneData | null,
    furniture: [] as ThreeFurnitureItem[],
    // 大图相机模式:overview=俯视全景浏览(进空间默认);interior=平视机位(点机位/已出图)
    viewMode: "overview" as "overview" | "interior",
    viewerCamera: null as CameraPreset | null,
    overviewCamera: null as OverviewCamera | null,
    presetViews: [] as PresetView[],
    showViewer: false,
    showImage: false,
    renderDisabled: true,
    renderButtonText: "渲染该空间",
    renderProgress: 0,
  },

  plan: null as FloorPlanSearchResult | null,
  style: null as StyleTemplate | null,
  pollingTimer: null as number | null,
  progressTimer: null as number | null,
  // 每空间当前生效机位(含单指微调后的视线落点),渲染提交以此为准
  cameraByRoom: {} as Record<string, CameraPreset>,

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
    this.stopProgress();
  },

  async loadSpaces(): Promise<void> {
    const plan = this.plan;
    if (!plan) {
      return;
    }
    this.setData({ loading: true, errorText: "" });
    try {
      const [layout, snapshots] = await Promise.all([
        getStructureLayout(this.data.snapshotId),
        createFloorplanSnapshot(plan.plan_id), // 幂等:同 plan 复用既有快照
      ]);
      const spaces: SpaceItem[] = [];
      for (const room of layout.rooms ?? []) {
        const localPolygon = (room.polygon ?? []) as number[][];
        const area = polygonAreaSqm(localPolygon);
        if (area < MIN_ROOM_AREA_SQM) {
          continue; // 碎片房间不列
        }
        // 机位预设在世界坐标多边形上计算(与后端 RoomCameraOverride 同坐标系)
        const worldPolygon = localPolygon.map((point) => ({
          x: room.origin_world_x + point[0],
          y: room.origin_world_y + point[1],
        }));
        // 房内家具平面位置(世界坐标)+ 占地面积 → 机位注视点瞄准主角家具、居中构图
        const furniturePoints = (room.items ?? []).map((item) => ({
          areaMm2: item.width_mm * item.depth_mm,
          xMm: room.origin_world_x + item.x_mm,
          yMm: room.origin_world_y + item.y_mm,
        }));
        spaces.push({
          roomId: room.room_id,
          label: room.room_label,
          areaText: `${area.toFixed(1)}㎡`,
          state: "idle",
          imageUrl: "",
          presets: roomCameraPresets(worldPolygon, furniturePoints),
          overview: roomOverviewCamera(worldPolygon, furniturePoints),
          presetIndex: 0,
          renderedPresetIndex: -1,
          thumbs: [],
        });
      }
      if (spaces.length === 0) {
        this.setData({ loading: false, errorText: "没有可渲染的空间" });
        return;
      }
      this.setData({
        loading: false,
        spaces,
        sceneData: toThreeSceneData(snapshots.structure_snapshot),
        furniture: toThreeFurnitureItems(layout),
      });
      this.selectSpace(spaces[0].roomId); // 默认进入第一个空间的 3D 预览
    } catch (error) {
      this.setData({ loading: false, errorText: getErrorMessage(error, "空间列表加载失败") });
    }
  },

  onTapSpace(e: WechatMiniprogram.TouchEvent): void {
    const roomId = String((e.currentTarget.dataset as { roomId: string }).roomId);
    this.selectSpace(roomId);
  },

  selectSpace(roomId: string): void {
    const found = this.data.spaces.find((item) => item.roomId === roomId);
    if (!found) {
      return;
    }
    // 落到已出图空间:回到出图机位平视、大图展示效果图;否则默认俯视全景浏览整房
    const isRenderedDone = found.state === "done" && found.renderedPresetIndex >= 0;
    const targetIndex = isRenderedDone ? found.renderedPresetIndex : found.presetIndex;
    const space =
      targetIndex === found.presetIndex ? found : { ...found, presetIndex: targetIndex };
    const camera = this.cameraByRoom[roomId] ?? space.presets[targetIndex] ?? null;
    if (camera) {
      this.cameraByRoom[roomId] = camera;
    }
    const viewMode: "overview" | "interior" = isRenderedDone ? "interior" : "overview";
    const spaces =
      space === found
        ? this.data.spaces
        : this.data.spaces.map((item) => (item.roomId === roomId ? space : item));
    this.setData({
      spaces,
      active: space,
      activeRoomId: roomId,
      viewMode,
      viewerCamera: camera,
      overviewCamera: space.overview,
    });
    this.syncStage();
    if (space.thumbs.length === 0 && space.presets.length > 0) {
      void this.generateThumbs(roomId);
    }
  },

  onTapPreset(e: WechatMiniprogram.TouchEvent): void {
    const index = Number((e.currentTarget.dataset as { index: number }).index);
    const roomId = this.data.activeRoomId;
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    const preset = space?.presets[index];
    if (!space || !preset) {
      return;
    }
    this.cameraByRoom[roomId] = preset; // 换机位重置单指微调
    // 选中即从俯视全景切到该机位平视:非出图机位 → 大图展示该机位 3D 预览;出图机位 → 回到效果图
    // (由 syncStage 按 viewMode + presetIndex vs renderedPresetIndex 派生)
    this.setData({ viewMode: "interior", viewerCamera: preset });
    this.updateSpace(roomId, { presetIndex: index });
    // 从效果图(canvas display:none)切到 3D 预览:原生 canvas 恢复后按需重绘,主动补一帧
    wx.nextTick(() => {
      (this.selectComponent("#space-viewer") as unknown as SpaceViewer)?.renderFrame();
    });
  },

  handleCameraChange(e: WechatMiniprogram.CustomEvent<CameraPreset>): void {
    const roomId = this.data.activeRoomId;
    if (roomId) {
      this.cameraByRoom[roomId] = e.detail; // 微调后的机位,提交渲染用
    }
  },

  // 逐机位截图出缩略图;canvas 懒初始化未就绪时重试
  async generateThumbs(roomId: string): Promise<void> {
    const viewer = this.selectComponent("#space-viewer") as unknown as SpaceViewer;
    const presets = this.data.spaces.find((item) => item.roomId === roomId)?.presets ?? [];
    if (!viewer || presets.length === 0) {
      return;
    }
    for (let attempt = 0; attempt < THUMB_MAX_ATTEMPTS; attempt += 1) {
      try {
        const thumbs: string[] = [];
        for (const preset of presets) {
          thumbs.push(await viewer.snapshotView(preset));
        }
        this.updateSpace(roomId, { thumbs });
        viewer.renderFrame(); // 恢复当前选中机位画面
        return;
      } catch {
        await new Promise((resolve) => setTimeout(resolve, THUMB_RETRY_DELAY_MS));
      }
    }
  },

  handleTapRender(): void {
    const space = this.data.active;
    if (!space || this.data.renderDisabled) {
      return;
    }
    if (this.data.spaces.some((item) => item.state === "rendering")) {
      wx.showToast({ title: "请等当前空间渲染完成", icon: "none" });
      return;
    }
    void this.renderSpace(space.roomId);
  },

  async renderSpace(roomId: string): Promise<void> {
    const plan = this.plan;
    const style = this.style;
    if (!plan || !style) {
      return;
    }
    const camera = this.cameraByRoom[roomId] ?? null;
    const presetIndex = this.data.spaces.find((item) => item.roomId === roomId)?.presetIndex ?? 0;
    // 切平视:出图机位是平视(俯视全景仅浏览),完成后大图落到效果图而非退回俯视
    this.setData({ viewMode: "interior" });
    // 记录出图机位:完成后 presetIndex===renderedPresetIndex → 大图展示效果图
    this.updateSpace(roomId, {
      state: "rendering",
      imageUrl: "",
      renderedPresetIndex: presetIndex,
    });
    this.startProgress();
    try {
      const job = await createRenderJob(
        {
          plan_id: plan.plan_id,
          style_template_id: style.id,
          structure_room_ids: [roomId],
          // 所见即所得:3D 预览选定机位直达控制图相机(缺省=后端启发式机位)
          room_cameras: camera
            ? [{
                room_id: roomId,
                eye_x_mm: camera.eyeXMm,
                eye_y_mm: camera.eyeYMm,
                target_x_mm: camera.targetXMm,
                target_y_mm: camera.targetYMm,
              }]
            : [],
        },
        { idempotencyKey: createIdempotencyKey(`render-space-${roomId}-${Date.now()}`) },
      );
      // COMPILER-001：非阻塞影子编译对账；失败不影响轮询/可见预览
      const shadowSceneId = job.scenes?.[0]?.id;
      if (shadowSceneId) {
        void runCompiledPreviewShadow({
          jobId: job.id,
          sceneId: shadowSceneId,
          sceneData: this.data.sceneData,
          furniture: this.data.furniture.filter((item) => {
            // 仅对账当前出图空间家具（slot 前缀或世界坐标已按房间过滤不足时退回全部）
            return !item.slotId || item.slotId.startsWith(`${roomId}:`) || item.slotId.includes(roomId);
          }),
          camera: camera ?? this.cameraByRoom[roomId] ?? null,
        });
      }
      this.pollSpace(roomId, job.id);
    } catch (error) {
      this.stopProgress();
      this.updateSpace(roomId, { state: "failed" });
      wx.showToast({ title: getErrorMessage(error, "渲染发起失败"), icon: "none" });
    }
  },

  // 模拟进度(轮询只有状态无百分比):先快后慢逼近 95%,完成时冲满
  startProgress(): void {
    this.stopProgress();
    this.setData({ renderProgress: 4 });
    this.progressTimer = setInterval(() => {
      const current = this.data.renderProgress;
      const next = Math.min(95, current + Math.max(1, Math.round((95 - current) * 0.06)));
      if (next !== current) {
        this.setData({ renderProgress: next });
      }
    }, 900);
  },

  stopProgress(): void {
    if (this.progressTimer !== null) {
      clearInterval(this.progressTimer);
      this.progressTimer = null;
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
        this.stopProgress();
        this.setData({ renderProgress: 100 });
        const url = firstImageUrl(job);
        this.updateSpace(roomId, url ? { state: "done", imageUrl: url } : { state: "failed" });
      } else if (isRenderJobFailed(job.status)) {
        this.stopPolling();
        this.stopProgress();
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
    this.syncStage();
  },

  // 大图区状态机:效果图(已出图 && 选中的正是出图机位)| 渲染中冻结帧+进度条 |
  // live 3D 预览(其余:未渲/失败/已出图但切到别的机位)。点机位即切视图,由此派生。
  syncStage(): void {
    const active = this.data.active;
    const isRendering = active?.state === "rendering";
    const showImage = Boolean(
      active
        && active.state === "done"
        && active.imageUrl
        && this.data.viewMode === "interior"
        && active.presetIndex === active.renderedPresetIndex,
    );
    // 渲染中走冻结帧块,live canvas 隐藏(否则原生 canvas 盖住冻结帧+进度条)
    const showViewer = Boolean(active && this.data.sceneData && !showImage && !isRendering);
    const presetViews: PresetView[] = (active?.presets ?? []).map((_, index) => ({
      id: String(index),
      thumb: active?.thumbs[index] ?? "",
    }));
    this.setData({
      showViewer,
      showImage,
      presetViews,
      renderDisabled: !active || active.state === "rendering",
      renderButtonText:
        active?.state === "rendering"
          ? "渲染中…"
          : active?.state === "done"
            ? active.presetIndex === active.renderedPresetIndex
              ? "重新渲染" // 停在出图机位:重出这张
              : "渲染该视角" // 切到了别的机位:出这个新视角
            : "渲染该空间",
    });
  },

  stopPolling(): void {
    if (this.pollingTimer !== null) {
      clearInterval(this.pollingTimer);
      this.pollingTimer = null;
    }
  },
});
