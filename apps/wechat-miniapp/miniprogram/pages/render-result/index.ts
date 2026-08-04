import type { RenderAsset, RenderJob, RenderScene } from "../../models/render";
import {
  getResultSourceLabel,
  getResultStatusCopy,
  getSceneFailureCopy,
  getSceneResultKind,
  getSceneStatusText,
  getShadowQualityText,
  getSelectedRenderAssets,
  getSelectedSceneAsset,
} from "../../models/render";
import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  listUserRenderJobs,
  saveLatestRenderJob,
  saveSelectedPlan,
  saveSelectedStructureSnapshot,
  saveSelectedStyleTemplate,
} from "../../services/api";

interface RoomView {
  id: string;
  roomName: string;
  shortName: string;
  imageUrl: string;
  previewUrl: string;
  isReady: boolean;
  placeholderTitle: string;
  qualityText: string;
  resultKind: ReturnType<typeof getSceneResultKind>;
  sourceLabel: string;
  statusText: string;
  sizeText: string;
}

const ROOM_TYPE_TEXT: Record<string, string> = {
  balcony: "阳台",
  bathroom: "卫生间",
  bedroom: "主卧",
  dining_room: "餐厅",
  kitchen: "厨房",
  living_room: "客厅",
  restaurant: "餐厅",
  second_bedroom: "次卧",
  study: "书房",
};

const ROOM_SHORT_TEXT: Record<string, string> = {
  balcony: "阳",
  bathroom: "卫",
  bedroom: "卧",
  dining_room: "餐",
  kitchen: "厨",
  living_room: "厅",
  restaurant: "餐",
  second_bedroom: "卧",
  study: "书",
};

function getRoomName(scene: RenderScene, index: number): string {
  return ROOM_TYPE_TEXT[scene.room_type] || scene.room_type || `空间 ${index + 1}`;
}

function getShortName(scene: RenderScene, roomName: string): string {
  return ROOM_SHORT_TEXT[scene.room_type] || roomName.charAt(0) || "图";
}

function isDisplayableImageUrl(imageUrl: string): boolean {
  return imageUrl.startsWith("http://") || imageUrl.startsWith("https://");
}

function confirmRegeneration(): Promise<boolean> {
  return new Promise((resolve) => {
    wx.showModal({
      cancelText: "保留当前结果",
      confirmColor: "#E8663A",
      confirmText: "选择新视角",
      content: "将返回空间页重新选择视角，并在确认后创建新的渲染任务。当前结果会保留。",
      fail: () => resolve(false),
      success: (result) => resolve(result.confirm),
      title: "重新生成效果图",
    });
  });
}

function toRooms(
  job: RenderJob,
  recentByRoom: Record<string, RenderAsset> = {},
): RoomView[] {
  const scenes = job.scenes ?? [];

  if (scenes.length === 0) {
    return getSelectedRenderAssets(job)
      .filter((asset) => isDisplayableImageUrl(asset.image_url))
      .map((asset, index) => ({
        id: asset.id,
        roomName: `空间 ${index + 1}`,
        shortName: "图",
        imageUrl: asset.image_url,
        previewUrl: asset.image_url,
        isReady: true,
        placeholderTitle: "效果图已生成",
        qualityText: "尚无质量报告",
        resultKind: "ai_result",
        sourceLabel: "AI 效果图",
        statusText: "完成",
        sizeText: `${asset.width} × ${asset.height}`,
      }));
  }

  return scenes.map((scene, index) => {
    const selectedAsset = getSelectedSceneAsset(scene);
    const recentAsset = scene.structure_room_id
      ? recentByRoom[scene.structure_room_id]
      : undefined;
    const resultKind = getSceneResultKind(scene, recentAsset);
    const chosenAsset = selectedAsset ?? recentAsset;
    const asset = chosenAsset && isDisplayableImageUrl(chosenAsset.image_url)
      ? selectedAsset
        ? selectedAsset
        : recentAsset
      : undefined;
    const isReady = Boolean(asset);
    const roomName = getRoomName(scene, index);
    const failureCopy = !asset && (
      scene.status === "FAILED" || scene.status === "SUCCEEDED"
    )
      ? getSceneFailureCopy(scene)
      : null;

    return {
      id: scene.id,
      roomName,
      shortName: getShortName(scene, roomName),
      imageUrl: asset?.image_url ?? "",
      previewUrl: asset?.image_url ?? "",
      isReady,
      placeholderTitle: (
        resultKind === "camera_preview"
          ? "当前机位预览已保留"
          : failureCopy?.title ?? `我的${roomName}效果图`
      ),
      qualityText: getShadowQualityText(scene),
      resultKind,
      sourceLabel: getResultSourceLabel(resultKind),
      statusText: (
        resultKind === "recent_result"
          ? "当前任务未生成新图，正在展示最近一次结果"
          : failureCopy?.note ?? getSceneStatusText(scene)
      ),
      sizeText: asset ? `${asset.width} × ${asset.height}` : "",
    };
  });
}

function formatArea(area: number): string {
  if (area <= 0) {
    return "--";
  }
  return `${Math.round(area)}㎡`;
}

Page({
  data: {
    activeRoom: null as RoomView | null,
    areaText: "--",
    counterText: "",
    currentIndex: 0,
    errorMessage: "",
    heroMode: "placeholder" as "image" | "placeholder",
    isFavorited: false,
    job: null as RenderJob | null,
    jobId: "",
    loading: false,
    placeholderSub: "效果图生成后将在此展示",
    placeholderTitle: "效果图准备中",
    navPaddingRight: 16,
    rooms: [] as RoomView[],
    showFloorplan: false,
    statusBarHeight: 44,
  },

  recentByRoom: {} as Record<string, RenderAsset>,

  onLoad(options: Record<string, string | undefined>) {
    const { statusBarHeight, windowWidth } = wx.getWindowInfo();
    const menu = wx.getMenuButtonBoundingClientRect();
    this.setData({
      navPaddingRight: windowWidth - menu.left + 16,
      statusBarHeight,
    });

    const latestJob = getLatestRenderJob();
    const jobId = options.jobId ? decodeURIComponent(options.jobId) : latestJob?.id ?? "";

    if (!jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    this.setData({ jobId });

    if (latestJob?.id === jobId) {
      this.renderJob(latestJob);
    }

    void this.loadJob();
  },

  async onPullDownRefresh() {
    try {
      await this.loadJob();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  handleBack() {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack();
    } else {
      wx.reLaunch({ url: "/pages/home/index" });
    }
  },

  handlePrev() {
    const total = this.data.rooms.length;
    if (total < 2) {
      return;
    }
    const next = (this.data.currentIndex - 1 + total) % total;
    this.applyIndex(next);
  },

  handleNext() {
    const total = this.data.rooms.length;
    if (total < 2) {
      return;
    }
    const next = (this.data.currentIndex + 1) % total;
    this.applyIndex(next);
  },

  handleSelectIndex(event: WechatMiniprogram.TouchEvent) {
    const index = Number(event.currentTarget.dataset.index ?? -1);
    if (Number.isNaN(index) || index < 0 || index >= this.data.rooms.length) {
      return;
    }
    this.applyIndex(index);
  },

  handleToggleFloorplan() {
    const showFloorplan = !this.data.showFloorplan;
    this.setData({ showFloorplan });
    this.refreshHero(this.data.currentIndex, showFloorplan);
  },

  handleToggleFavorite() {
    const isFavorited = !this.data.isFavorited;
    this.setData({ isFavorited });
    wx.showToast({
      title: isFavorited ? "已收藏" : "已取消收藏",
      icon: "none",
    });
  },

  async handleSaveImage() {
    const imageUrl = this.data.activeRoom?.imageUrl;
    if (!imageUrl) {
      wx.showToast({ title: "暂无可保存的效果图", icon: "none" });
      return;
    }

    wx.showLoading({ title: "保存中..." });

    try {
      const downloadRes = await new Promise<{ tempFilePath: string }>((resolve, reject) => {
        wx.downloadFile({ url: imageUrl, success: resolve, fail: reject });
      });

      await new Promise<void>((resolve, reject) => {
        wx.saveImageToPhotosAlbum({
          filePath: downloadRes.tempFilePath,
          success: () => resolve(),
          fail: reject,
        });
      });

      wx.hideLoading();
      wx.showToast({ title: "已保存到相册", icon: "success" });
    } catch {
      wx.hideLoading();
      wx.showToast({ title: "保存失败，请检查相册权限", icon: "none" });
    }
  },

  // ── Regenerate ──

  // 与主流程同构:恢复该任务的户型/风格上下文,进逐空间渲染页重渲
  // (旧逻辑:创建整户旧式任务 → render-wait——丢房间名覆盖、无 room_cameras、
  // 构图与 render-space 不同源,且 UI 写死「2点」与后端每任务扣 1 次额度不符)
  async handleRegenerate() {
    const job = this.data.job;

    if (!job) {
      return;
    }

    const snapshot = job.floor_plan_snapshot;
    const structureSnapshotId = job.structure_snapshot?.id;

    if (!snapshot?.source_plan_id || !job.style_template?.id || !structureSnapshotId) {
      this.setData({ errorMessage: "缺少户型或风格信息，请重新选择后再生成" });
      return;
    }

    if (!(await confirmRegeneration())) {
      return;
    }

    saveSelectedPlan({
      plan_id: snapshot.source_plan_id,
      city: snapshot.city,
      community_name: snapshot.community_name,
      name: snapshot.name,
      area_square_meters: snapshot.area_square_meters,
      room_summary: snapshot.room_summary,
      source: "kujiale",
    });
    if (job.structure_snapshot) {
      saveSelectedStructureSnapshot(snapshot.source_plan_id, job.structure_snapshot);
    }
    saveSelectedStyleTemplate(job.style_template);
    wx.navigateTo({
      url: `/pages/render-space/index?snapshotId=${encodeURIComponent(structureSnapshotId)}`,
    });
  },

  // ── Data loading ──

  async loadJob() {
    const jobId = this.data.jobId;

    if (!jobId) {
      return;
    }

    this.setData({ errorMessage: "", loading: true });

    try {
      const job = await getRenderJob(jobId);
      saveLatestRenderJob(job);
      this.renderJob(job);
      void this.loadRecentResults(job);
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "结果刷新失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  renderJob(job: RenderJob) {
    const rooms = toRooms(job, this.recentByRoom);
    const area = job.floor_plan_snapshot?.area_square_meters ?? 0;
    const index = Math.min(this.data.currentIndex, Math.max(rooms.length - 1, 0));

    this.setData({
      areaText: formatArea(area),
      job,
      rooms,
    });

    this.applyIndex(index);
  },

  async loadRecentResults(job: RenderJob) {
    const missingRoomIds = new Set(
      (job.scenes ?? [])
        .filter((scene) => !getSelectedSceneAsset(scene))
        .map((scene) => scene.structure_room_id)
        .filter((roomId): roomId is string => Boolean(roomId)),
    );
    if (missingRoomIds.size === 0) return;

    try {
      const sourcePlanId = job.floor_plan_snapshot?.source_plan_id;
      if (!sourcePlanId) return;
      const jobs = await listUserRenderJobs();
      for (const item of jobs.slice(0, 8)) {
        if (item.id === job.id) continue;
        if (item.floor_plan_snapshot?.source_plan_id !== sourcePlanId) continue;
        const previous = await getRenderJob(item.id);
        for (const scene of previous.scenes ?? []) {
          const roomId = scene.structure_room_id;
          const asset = getSelectedSceneAsset(scene);
          if (roomId && missingRoomIds.has(roomId) && asset) {
            this.recentByRoom[roomId] = asset;
            missingRoomIds.delete(roomId);
          }
        }
        if (missingRoomIds.size === 0) break;
      }
      this.renderJob(job);
    } catch {
      // 最近结果是非阻断兜底；当前任务状态仍可正常展示。
    }
  },

  applyIndex(index: number) {
    const rooms = this.data.rooms;
    const total = rooms.length;
    const counterText = total > 0 ? `${index + 1} / ${total}` : "";

    this.setData({ currentIndex: index, counterText });
    this.refreshHero(index, this.data.showFloorplan);
  },

  refreshHero(index: number, showFloorplan: boolean) {
    const activeRoom = this.data.rooms[index] ?? null;

    if (showFloorplan) {
      const job = this.data.job;
      this.setData({
        activeRoom,
        heroMode: "placeholder",
        placeholderTitle: "原始户型图",
        placeholderSub: job?.floor_plan_snapshot?.name ?? "户型结构图",
      });
      return;
    }

    if (activeRoom && activeRoom.isReady) {
      this.setData({ activeRoom, heroMode: "image" });
      return;
    }

    this.setData({
      activeRoom,
      heroMode: "placeholder",
      placeholderTitle: activeRoom?.placeholderTitle ?? getResultStatusCopy(this.data.job!).title,
      placeholderSub: activeRoom?.statusText ?? getResultStatusCopy(this.data.job!).note,
    });
  },
});
