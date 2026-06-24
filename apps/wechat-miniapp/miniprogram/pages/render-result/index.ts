import type { RenderJob, RenderScene } from "../../models/render";
import {
  getRenderAssets,
  getSceneStatusText,
} from "../../models/render";
import {
  createIdempotencyKey,
  createRenderJob,
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";
import { requestRenderDoneSubscription } from "../../services/subscribe-message";

interface RoomView {
  id: string;
  roomName: string;
  shortName: string;
  imageUrl: string;
  previewUrl: string;
  isReady: boolean;
  statusText: string;
  sizeText: string;
}

const REGEN_COST = 2;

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

function toRooms(job: RenderJob): RoomView[] {
  const scenes = job.scenes ?? [];

  if (scenes.length === 0) {
    return getRenderAssets(job)
      .filter((asset) => isDisplayableImageUrl(asset.image_url))
      .map((asset, index) => ({
        id: asset.id,
        roomName: `空间 ${index + 1}`,
        shortName: "图",
        imageUrl: asset.image_url,
        previewUrl: asset.image_url,
        isReady: true,
        statusText: "完成",
        sizeText: `${asset.width} × ${asset.height}`,
      }));
  }

  return scenes.map((scene, index) => {
    const asset = scene.assets?.find((item) => isDisplayableImageUrl(item.image_url));
    const isReady = Boolean(asset);
    const roomName = getRoomName(scene, index);

    return {
      id: scene.id,
      roomName,
      shortName: getShortName(scene, roomName),
      imageUrl: asset?.image_url ?? "",
      previewUrl: asset?.image_url ?? "",
      isReady,
      statusText: getSceneStatusText(scene),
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
    regenCost: REGEN_COST,
    regenerateIdempotencyKey: "",
    regenerating: false,
    rooms: [] as RoomView[],
    showFloorplan: false,
    statusBarHeight: 44,
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });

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

  onShareAppMessage() {
    const imageUrl = this.data.activeRoom?.previewUrl || "/assets/images/interior-modern.jpg";

    return {
      imageUrl,
      path: "/pages/plan-search/index",
      title: "我刚生成了家的装修效果图",
    };
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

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

  async handleRegenerate() {
    const job = this.data.job;

    if (this.data.regenerating || !job) {
      return;
    }

    if (!job.floor_plan_snapshot?.source_plan_id || !job.style_template?.id) {
      this.setData({ errorMessage: "缺少户型或风格信息，请重新选择后再生成" });
      return;
    }

    const idempotencyKey =
      this.data.regenerateIdempotencyKey || createIdempotencyKey("miniapp-regenerate-render-job");

    this.setData({
      errorMessage: "",
      regenerateIdempotencyKey: idempotencyKey,
      regenerating: true,
    });

    try {
      const nextJob = await createRenderJob(
        {
          plan_id: job.floor_plan_snapshot.source_plan_id,
          style_template_id: job.style_template.id,
        },
        { idempotencyKey },
      );

      saveLatestRenderJob(nextJob);
      this.setData({ regenerateIdempotencyKey: "" });
      await requestRenderDoneSubscription();
      wx.redirectTo({
        url: `/pages/render-wait/index?jobId=${encodeURIComponent(nextJob.id)}`,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "重新生成失败"),
      });
    } finally {
      this.setData({ regenerating: false });
    }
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
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "结果刷新失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  renderJob(job: RenderJob) {
    const rooms = toRooms(job);
    const area = job.floor_plan_snapshot?.area_square_meters ?? 0;
    const index = Math.min(this.data.currentIndex, Math.max(rooms.length - 1, 0));

    this.setData({
      areaText: formatArea(area),
      job,
      rooms,
    });

    this.applyIndex(index);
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
      placeholderTitle: activeRoom ? `我的${activeRoom.roomName}效果图` : "效果图准备中",
      placeholderSub: activeRoom?.statusText ?? "效果图生成后将在此展示",
    });
  },
});
