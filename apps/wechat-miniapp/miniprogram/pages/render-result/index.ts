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
  getAppConfig,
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

interface ResultSpaceTabView {
  id: string;
  imageUrl: string;
  isActive: boolean;
  isReady: boolean;
  previewUrl: string;
  roomName: string;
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

function toResultSpaceTabs(job: RenderJob, activeAssetId: string): ResultSpaceTabView[] {
  const scenes = job.scenes ?? [];

  if (scenes.length === 0) {
    return toResultAssets(job).map((asset) => ({
      id: asset.id,
      imageUrl: asset.imageUrl,
      isActive: asset.id === activeAssetId,
      isReady: true,
      previewUrl: asset.previewUrl,
      roomName: asset.roomName,
      statusText: asset.statusText,
    }));
  }

  return scenes.map((scene, index) => {
    const asset = scene.assets?.find((item) => isDisplayableImageUrl(item.image_url));
    const isReady = Boolean(asset);
    const tabId = asset?.id ?? scene.id;

    return {
      id: tabId,
      imageUrl: asset?.image_url ?? "",
      isActive: isReady && tabId === activeAssetId,
      isReady,
      previewUrl: asset?.image_url ?? "",
      roomName: getRoomName(scene, index),
      statusText: getSceneStatusText(scene),
    };
  });
}

function getActiveAsset(resultAssets: ResultAssetView[], activeAssetId: string): ResultAssetView | null {
  if (resultAssets.length === 0) {
    return null;
  }

  return resultAssets.find((asset) => asset.id === activeAssetId) ?? resultAssets[0];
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

function getStatusBadgeText(successCount: number, totalCount: number, fallback: string): string {
  if (totalCount > 0) {
    return `${successCount}/${totalCount} 空间已生成`;
  }

  return fallback;
}

function getSummaryStateText(job: RenderJob): string {
  switch (job.status) {
    case "SUCCEEDED":
      return "全部完成";
    case "PARTIAL_READY":
      return "部分完成";
    case "FAILED":
      return "生成失败";
    case "EXPIRED":
      return "已过期";
    default:
      return isRenderJobInProgress(job.status) ? "生成中" : "已同步";
  }
}

function getStyleName(job: RenderJob | null): string {
  return job?.style_template?.name ?? "已选风格";
}

function getPlanSummaryText(job: RenderJob | null): string {
  const snapshot = job?.floor_plan_snapshot;

  if (!snapshot) {
    return "户型信息同步中";
  }

  const area = snapshot.area_square_meters ? `${Math.round(snapshot.area_square_meters)}㎡` : "";
  const roomSummary = snapshot.room_summary ?? "";

  return [area, roomSummary].filter(Boolean).join(" · ") || snapshot.name;
}

function getPlanNameText(job: RenderJob | null): string {
  return job?.floor_plan_snapshot?.name ?? "已选户型";
}

Page({
  data: {
    activeAsset: null as ResultAssetView | null,
    canContinueWait: false,
    canRegenerate: false,
    canSubmitLead: false,
    completionText: "等待同步",
    consultLeadEnabled: true,
    errorMessage: "",
    heroMetaText: "点击图片可全屏预览",
    imageLoadErrorVisible: false,
    job: null as RenderJob | null,
    jobId: "",
    loading: false,
    planSummaryText: "户型信息同步中",
    previewUrls: [] as string[],
    progressText: "等待结果",
    regenerateIdempotencyKey: "",
    regenerating: false,
    resultAssets: [] as ResultAssetView[],
    resultNote: "等待任务结果同步",
    resultStateText: "生成中",
    resultStatusBadgeText: "任务仍在生成",
    resultTitle: "任务仍在生成",
    resultTone: "active",
    sceneTabs: [] as ResultSpaceTabView[],
    styleName: "已选风格",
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

    void this.loadAppConfig();
    void this.loadJob();
  },

  onShareAppMessage() {
    const imageUrl = this.data.activeAsset?.previewUrl ?? "/assets/images/interior-modern.jpg";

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

  handleContinueWait() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    wx.redirectTo({
      url: `/pages/render-wait/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleSelectSpace(event: WechatMiniprogram.TouchEvent) {
    const job = this.data.job;
    const assetId = String(event.currentTarget.dataset.assetId ?? "");

    if (!job || !assetId) {
      return;
    }

    const activeAsset = getActiveAsset(this.data.resultAssets, assetId);

    if (!activeAsset) {
      return;
    }

    this.setData({
      activeAsset,
      heroMetaText: `${this.data.styleName} · ${getPlanNameText(this.data.job)} · 点击图片可全屏预览`,
      sceneTabs: toResultSpaceTabs(job, activeAsset.id),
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

  async loadAppConfig() {
    try {
      const config = await getAppConfig();
      const job = this.data.job;

      this.setData({
        consultLeadEnabled: config.consult_lead_enabled,
        canSubmitLead:
          config.consult_lead_enabled && job !== null && !isRenderJobInProgress(job.status),
      });
    } catch {
      // 配置拉取失败时保持默认（显示咨询入口）；后端仍会兜底拦截提交。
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
    const previousActiveAssetId = this.data.activeAsset?.id ?? "";
    const activeAsset = getActiveAsset(resultAssets, previousActiveAssetId);
    const activeAssetId = activeAsset?.id ?? "";
    const successCount = job.completed_scene_count;
    const styleName = getStyleName(job);

    this.setData({
      activeAsset,
      canContinueWait: isRenderJobInProgress(job.status),
      canRegenerate: !isRenderJobInProgress(job.status) && canRegenerateJob(job),
      canSubmitLead: this.data.consultLeadEnabled && !isRenderJobInProgress(job.status),
      completionText: totalCount > 0 ? `${successCount}/${totalCount} 空间` : getSceneProgressText(job),
      heroMetaText: `${styleName} · ${getPlanNameText(job)} · 点击图片可全屏预览`,
      imageLoadErrorVisible: false,
      job,
      planSummaryText: getPlanSummaryText(job),
      previewUrls: resultAssets.map((asset) => asset.previewUrl),
      progressText: getSceneProgressText(job),
      resultNote: statusCopy.note,
      resultAssets,
      resultStateText: getSummaryStateText(job),
      resultStatusBadgeText: getStatusBadgeText(successCount, totalCount, statusCopy.title),
      resultTitle: statusCopy.title,
      resultTone: statusCopy.tone,
      sceneTabs: toResultSpaceTabs(job, activeAssetId),
      styleName,
      successCount,
      totalCount,
    });
  },
});
