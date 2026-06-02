import type { RenderJob, RenderScene } from "../../models/render";
import {
  getRenderAssets,
  getResultStatusCopy,
  getSceneStatusText,
  getSceneProgressText,
  isRenderJobInProgress,
} from "../../models/render";
import {
  createIdempotencyKey,
  createRenderJob,
  type FloorPlanSearchResult,
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
  saveSelectedPlan,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";
import { requestRenderDoneSubscription } from "../../services/subscribe-message";

interface ResultAssetView {
  id: string;
  imageUrl: string;
  previewUrl: string;
  roomName: string;
  sizeText: string;
  statusText: string;
}

const ROOM_TYPE_TEXT: Record<string, string> = {
  bedroom: "主卧",
  kitchen: "厨房",
  living_room: "客厅",
  restaurant: "餐厅",
};

function getRoomName(scene: RenderScene, index: number): string {
  return ROOM_TYPE_TEXT[scene.room_type] || scene.room_type || `空间 ${index + 1}`;
}

function isDisplayableImageUrl(imageUrl: string): boolean {
  return imageUrl.startsWith("http://") || imageUrl.startsWith("https://");
}

function toResultAssets(job: RenderJob): ResultAssetView[] {
  const scenes = job.scenes ?? [];

  if (scenes.length === 0) {
    return getRenderAssets(job)
      .filter((asset) => isDisplayableImageUrl(asset.image_url))
      .map((asset, index) => ({
        id: asset.id,
        imageUrl: asset.image_url,
        previewUrl: asset.image_url,
        roomName: `空间 ${index + 1}`,
        sizeText: `${asset.width} × ${asset.height}`,
        statusText: "完成",
      }));
  }

  return scenes.flatMap((scene, index) => {
    const asset = scene.assets?.[0];

    if (!asset) {
      return [];
    }

    if (!isDisplayableImageUrl(asset.image_url)) {
      return [];
    }

    return {
      id: asset.id,
      imageUrl: asset.image_url,
      previewUrl: asset.image_url,
      roomName: getRoomName(scene, index),
      sizeText: `${asset.width} × ${asset.height}`,
      statusText: getSceneStatusText(scene),
    };
  });
}

function toSelectedPlan(job: RenderJob): FloorPlanSearchResult | null {
  const snapshot = job.floor_plan_snapshot;

  if (!snapshot) {
    return null;
  }

  return {
    area_square_meters: snapshot.area_square_meters,
    city: snapshot.city,
    community_name: snapshot.community_name,
    name: snapshot.name,
    plan_id: snapshot.source_plan_id,
    room_summary: snapshot.room_summary,
    thumbnail_url: snapshot.raw_snapshot_url,
  };
}

function canRegenerateJob(job: RenderJob): boolean {
  return Boolean(job.floor_plan_snapshot?.source_plan_id && job.style_template?.id);
}

Page({
  data: {
    canContinueWait: false,
    canRegenerate: false,
    canSubmitLead: false,
    errorMessage: "",
    imageLoadErrorVisible: false,
    job: null as RenderJob | null,
    jobId: "",
    loading: false,
    previewUrls: [] as string[],
    primaryAsset: null as ResultAssetView | null,
    progressText: "等待结果",
    regenerateIdempotencyKey: "",
    regenerating: false,
    resultAssets: [] as ResultAssetView[],
    resultNote: "等待任务结果同步",
    resultTitle: "任务仍在生成",
    resultTone: "active",
    successCount: 0,
    totalCount: 0,
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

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
    const imageUrl = this.data.primaryAsset?.previewUrl ?? "/assets/images/interior-modern.jpg";

    return {
      imageUrl,
      path: "/pages/plan-search/index",
      title: "我刚生成了家的装修效果图",
    };
  },

  async handleRefresh() {
    await this.loadJob();
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    try {
      await this.handleRefresh();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  handleSubmitLead() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    wx.navigateTo({
      url: `/pages/lead-submit/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleBackHome() {
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleOpenTaskCenter() {
    wx.reLaunch({ url: "/pages/task-list/index" });
  },

  handleContinueWait() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    wx.redirectTo({
      url: `/pages/render-wait/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handlePreviewImage(event: WechatMiniprogram.TouchEvent) {
    const previewUrl = String(event.currentTarget.dataset.previewUrl ?? "");

    if (!previewUrl || this.data.previewUrls.length === 0) {
      return;
    }

    wx.previewImage({
      current: previewUrl,
      urls: this.data.previewUrls,
    });
  },

  handleImageError() {
    this.setData({
      imageLoadErrorVisible: true,
      resultNote: "图片加载失败，请刷新结果或稍后再试。",
    });
  },

  handleChoosePlan() {
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleChooseStyle() {
    const job = this.data.job;

    if (!job) {
      this.setData({ errorMessage: "请先刷新任务结果" });
      return;
    }

    const selectedPlan = toSelectedPlan(job);

    if (!selectedPlan) {
      this.setData({ errorMessage: "缺少户型快照，请重新选择户型" });
      return;
    }

    saveSelectedPlan(selectedPlan);
    wx.navigateTo({ url: "/pages/style-select/index" });
  },

  async handleRegenerate() {
    const job = this.data.job;

    if (!job?.floor_plan_snapshot?.source_plan_id || !job.style_template?.id) {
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

  async loadJob() {
    const jobId = this.data.jobId;

    if (!jobId) {
      return;
    }

    this.setData({
      errorMessage: "",
      loading: true,
    });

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
    const resultAssets = toResultAssets(job);
    const statusCopy = getResultStatusCopy(job);
    const totalCount = job.scenes?.length ?? resultAssets.length;

    this.setData({
      canContinueWait: isRenderJobInProgress(job.status),
      canRegenerate: !isRenderJobInProgress(job.status) && canRegenerateJob(job),
      canSubmitLead: !isRenderJobInProgress(job.status),
      imageLoadErrorVisible: false,
      job,
      previewUrls: resultAssets.map((asset) => asset.previewUrl),
      primaryAsset: resultAssets[0] ?? null,
      progressText: getSceneProgressText(job),
      resultNote: statusCopy.note,
      resultAssets,
      resultTitle: statusCopy.title,
      resultTone: statusCopy.tone,
      successCount: job.completed_scene_count,
      totalCount,
    });
  },
});
