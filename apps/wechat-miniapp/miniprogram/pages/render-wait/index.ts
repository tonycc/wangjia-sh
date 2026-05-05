import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";
import {
  getRenderJobStatusText,
  getSceneProgressText,
  isRenderJobReadyOrTerminal,
} from "../../models/render";

let pollingTimer: number | null = null;
let hasRedirected = false;

function stopPolling(): void {
  if (pollingTimer !== null) {
    clearInterval(pollingTimer);
    pollingTimer = null;
  }
}

Page({
  data: {
    errorMessage: "",
    jobId: "",
    loading: false,
    progressText: "正在提交渲染任务",
    statusText: "已创建",
  },

  onLoad(options: Record<string, string | undefined>) {
    const jobId = options.jobId ? decodeURIComponent(options.jobId) : getLatestRenderJob()?.id ?? "";
    hasRedirected = false;

    if (!jobId) {
      this.setData({ errorMessage: "缺少渲染任务 ID" });
      return;
    }

    this.setData({ jobId });
    void this.pollJob();
    stopPolling();
    pollingTimer = setInterval(() => {
      void this.pollJob();
    }, 3000);
  },

  onUnload() {
    stopPolling();
  },

  async handleRefresh() {
    await this.pollJob();
  },

  async pollJob() {
    const jobId = this.data.jobId;

    if (!jobId || hasRedirected) {
      return;
    }

    this.setData({
      errorMessage: "",
      loading: true,
    });

    try {
      const job = await getRenderJob(jobId);
      saveLatestRenderJob(job);

      this.setData({
        progressText: getSceneProgressText(job),
        statusText: getRenderJobStatusText(job.status),
      });

      if (isRenderJobReadyOrTerminal(job.status)) {
        hasRedirected = true;
        stopPolling();
        wx.redirectTo({
          url: `/pages/render-result/index?jobId=${encodeURIComponent(job.id)}`,
        });
      }
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "任务状态刷新失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
