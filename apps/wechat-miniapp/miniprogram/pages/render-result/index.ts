import type { RenderJob } from "../../models/render";
import {
  getRenderAssets,
  getRenderJobStatusText,
  getSceneProgressText,
} from "../../models/render";
import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";

interface ResultAssetView {
  id: string;
  imageUrl: string;
  previewable: boolean;
  sizeText: string;
}

function toResultAssets(job: RenderJob): ResultAssetView[] {
  return getRenderAssets(job).map((asset) => ({
    id: asset.id,
    imageUrl: asset.image_url,
    previewable: asset.image_url.startsWith("http://") || asset.image_url.startsWith("https://"),
    sizeText: `${asset.width} × ${asset.height}`,
  }));
}

Page({
  data: {
    errorMessage: "",
    job: null as RenderJob | null,
    jobId: "",
    loading: false,
    progressText: "等待结果",
    resultAssets: [] as ResultAssetView[],
    statusText: "已创建",
  },

  onLoad(options: Record<string, string | undefined>) {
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
    this.setData({
      job,
      progressText: getSceneProgressText(job),
      resultAssets: toResultAssets(job),
      statusText: getRenderJobStatusText(job.status),
    });
  },
});
