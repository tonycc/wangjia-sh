import type { RenderJob, RenderScene } from "../../models/render";
import {
  getRenderAssets,
  getRenderJobStatusText,
  getSceneStatusText,
  getSceneProgressText,
} from "../../models/render";
import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";

interface ResultAssetView {
  id: string;
  imageUrl: string;
  roomName: string;
  sizeText: string;
  statusText: string;
}

const FALLBACK_IMAGES = [
  "/assets/images/interior-modern.jpg",
  "/assets/images/interior-natural.jpg",
  "/assets/images/interior-urban.jpg",
];

const ROOM_TYPE_TEXT: Record<string, string> = {
  bedroom: "主卧",
  kitchen: "厨房",
  living_room: "客厅",
  restaurant: "餐厅",
};

function getRoomName(scene: RenderScene, index: number): string {
  return ROOM_TYPE_TEXT[scene.room_type] ?? `空间 ${index + 1}`;
}

function toResultAssets(job: RenderJob): ResultAssetView[] {
  const scenes = job.scenes ?? [];

  if (scenes.length === 0) {
    return getRenderAssets(job).map((asset, index) => ({
      id: asset.id,
      imageUrl: asset.image_url.startsWith("http") ? asset.image_url : FALLBACK_IMAGES[index % FALLBACK_IMAGES.length],
      roomName: `空间 ${index + 1}`,
      sizeText: `${asset.width} × ${asset.height}`,
      statusText: "完成",
    }));
  }

  return scenes.map((scene, index) => {
    const asset = scene.assets?.[0];
    const previewable =
      asset !== undefined &&
      (asset.image_url.startsWith("http://") || asset.image_url.startsWith("https://"));

    return {
      id: asset?.id ?? scene.id,
      imageUrl: previewable ? asset.image_url : FALLBACK_IMAGES[index % FALLBACK_IMAGES.length],
      roomName: getRoomName(scene, index),
      sizeText: asset ? `${asset.width} × ${asset.height}` : "本地预览图",
      statusText: getSceneStatusText(scene),
    };
  });
}

Page({
  data: {
    errorMessage: "",
    job: null as RenderJob | null,
    jobId: "",
    loading: false,
    primaryAsset: null as ResultAssetView | null,
    progressText: "等待结果",
    resultAssets: [] as ResultAssetView[],
    successCount: 0,
    statusText: "已创建",
    totalCount: 0,
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const latestJob = getLatestRenderJob();
    const jobId = options.jobId ? decodeURIComponent(options.jobId) : latestJob?.id ?? "";

    if (!jobId) {
      this.setData({ errorMessage: "缺少渲染任务 ID" });
      return;
    }

    this.setData({ jobId });

    if (latestJob?.id === jobId) {
      this.renderJob(latestJob);
    }

    void this.loadJob();
  },

  async handleRefresh() {
    await this.loadJob();
  },

  handleSubmitLead() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "缺少渲染任务 ID" });
      return;
    }

    wx.navigateTo({
      url: `/pages/lead-submit/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleBackHome() {
    wx.switchTab({ url: "/pages/plan-search/index" });
  },

  handleOpenTaskCenter() {
    wx.switchTab({ url: "/pages/task-list/index" });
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
    const totalCount = job.scenes?.length ?? resultAssets.length;

    this.setData({
      job,
      primaryAsset: resultAssets[0] ?? null,
      progressText: getSceneProgressText(job),
      resultAssets,
      statusText: getRenderJobStatusText(job.status),
      successCount: job.completed_scene_count,
      totalCount,
    });
  },
});
