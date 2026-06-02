import type { RenderJob, RenderScene } from "../../models/render";
import {
  getRenderJobStatusText,
  getSceneProgressText,
  getSceneStatusText,
  isRenderJobReadyOrTerminal,
} from "../../models/render";
import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";

interface SceneView {
  id: string;
  name: string;
  statusText: string;
  failureReason: string;
}

const ROOM_TYPE_TEXT: Record<string, string> = {
  bedroom: "卧室",
  kitchen: "厨房",
  living_room: "客厅",
  master_bedroom: "主卧",
  restaurant: "餐厅",
};

function getRoomName(scene: RenderScene, index: number): string {
  return ROOM_TYPE_TEXT[scene.room_type] || scene.room_type || `空间 ${index + 1}`;
}

function toSceneViews(job: RenderJob): SceneView[] {
  return (job.scenes ?? []).map((scene, index) => ({
    id: scene.id,
    name: getRoomName(scene, index),
    statusText: getSceneStatusText(scene),
    failureReason: scene.failure_reason ?? "",
  }));
}

Page({
  data: {
    areaText: "",
    canViewResult: false,
    communityText: "",
    errorMessage: "",
    job: null as RenderJob | null,
    jobId: "",
    loading: false,
    planText: "",
    progressText: "等待生成场景",
    sceneItems: [] as SceneView[],
    statusText: "已创建",
    styleText: "",
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const latestJob = getLatestRenderJob();
    const jobId = options.jobId ? decodeURIComponent(options.jobId) : latestJob?.id ?? "";

    if (!jobId) {
      this.setData({ errorMessage: "缺少渲染任务" });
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

  handleViewResult() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "缺少渲染任务" });
      return;
    }

    wx.redirectTo({
      url: `/pages/render-result/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleContinueWait() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "缺少渲染任务" });
      return;
    }

    wx.redirectTo({
      url: `/pages/render-wait/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleBackToTasks() {
    wx.reLaunch({ url: "/pages/task-list/index" });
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
        errorMessage: getErrorMessage(error, "任务详情加载失败"),
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  renderJob(job: RenderJob) {
    const plan = job.floor_plan_snapshot;
    const area = plan?.area_square_meters ? `${plan.area_square_meters}㎡` : "面积待同步";

    this.setData({
      areaText: area,
      canViewResult: isRenderJobReadyOrTerminal(job.status),
      communityText: plan?.community_name ?? "小区信息待同步",
      job,
      planText: plan?.name ?? "户型信息待同步",
      progressText: getSceneProgressText(job),
      sceneItems: toSceneViews(job),
      statusText: getRenderJobStatusText(job.status),
      styleText: job.style_template?.name ?? "风格信息待同步",
    });
  },
});
