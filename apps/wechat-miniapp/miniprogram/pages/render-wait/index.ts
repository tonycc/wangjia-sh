import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";
import { env } from "../../config/env";
import type { RenderJob, RenderJobStatus } from "../../models/render";
import {
  getSceneProgressText,
  isRenderJobFailed,
  isRenderJobResultReady,
} from "../../models/render";
import { guardProtectedPage } from "../../services/session";

let pollingTimer: number | null = null;
let hasRedirected = false;
let waitStartedAt = 0;

type StageState = "active" | "done" | "failed" | "pending";

interface StageItem {
  label: string;
  state: StageState;
  statusText: string;
}

const ROOM_TYPE_TEXT: Record<string, string> = {
  bedroom: "卧室",
  kitchen: "厨房",
  living_room: "客厅",
  restaurant: "餐厅",
};

const STAGE_PROGRESS: Record<RenderJobStatus, number> = {
  CREATED: 18,
  EXPIRED: 100,
  FAILED: 100,
  PARTIAL_READY: 88,
  PLAN_RESOLVED: 34,
  QUEUED: 54,
  RENDERING: 62,
  STRUCTURE_READY: 48,
  SUCCEEDED: 100,
};
const RENDERING_STAGE_BASE = STAGE_PROGRESS.RENDERING;
const RENDERING_STAGE_RANGE = 34;

function stopPolling(): void {
  if (pollingTimer !== null) {
    clearInterval(pollingTimer);
    pollingTimer = null;
  }
}

function getRoomText(roomType?: string): string {
  if (!roomType) {
    return "当前空间";
  }

  return ROOM_TYPE_TEXT[roomType] ?? roomType;
}

function getCurrentSpace(job: RenderJob): string {
  const scenes = job.scenes ?? [];
  const activeScene =
    scenes.find((scene) => scene.status === "RENDERING") ??
    scenes.find((scene) => scene.status === "PENDING") ??
    scenes[0];

  return getRoomText(activeScene?.room_type);
}

function getStageProgressValue(job: RenderJob): number {
  const total = job.scenes?.length ?? 0;

  if (job.status === "RENDERING" && total > 0) {
    const completedSceneCount = job.completed_scene_count + job.failed_scene_count;
    const renderingStage =
      RENDERING_STAGE_BASE + (completedSceneCount / total) * RENDERING_STAGE_RANGE;
    return Math.min(96, Math.round(renderingStage));
  }

  return STAGE_PROGRESS[job.status];
}

function getStageProgressStyle(job: RenderJob): string {
  return `width: ${getStageProgressValue(job)}%;`;
}

function getWaitStatusTitle(status: RenderJobStatus): string {
  if (
    status === "CREATED" ||
    status === "PLAN_RESOLVED" ||
    status === "STRUCTURE_READY" ||
    status === "QUEUED"
  ) {
    return "准备渲染";
  }

  if (status === "RENDERING") {
    return "正在渲染";
  }

  if (status === "PARTIAL_READY") {
    return "部分完成";
  }

  if (status === "SUCCEEDED") {
    return "渲染完成";
  }

  if (status === "EXPIRED") {
    return "任务已过期";
  }

  return "生成失败";
}

function getWaitStatusDetail(job: RenderJob): string {
  if (job.status === "CREATED") {
    return "任务已提交";
  }

  if (job.status === "PLAN_RESOLVED") {
    return "正在解析户型结构";
  }

  if (job.status === "STRUCTURE_READY" || job.status === "QUEUED") {
    return "等待资源分配";
  }

  if (job.status === "RENDERING") {
    return `正在生成${getCurrentSpace(job)}效果图`;
  }

  if (job.status === "PARTIAL_READY") {
    return "已有部分空间完成生成";
  }

  if (job.status === "SUCCEEDED") {
    return "全部空间已完成";
  }

  return job.failure_summary ?? "任务状态已停止";
}

function getWaitHeroTitle(status: RenderJobStatus): string {
  if (status === "FAILED") {
    return "生成失败";
  }

  if (status === "EXPIRED") {
    return "任务已过期";
  }

  if (status === "SUCCEEDED" || status === "PARTIAL_READY") {
    return "效果图已生成";
  }

  return "正在为您生成理想的家";
}

function getWaitHeroNote(job: RenderJob): string {
  if (job.status === "RENDERING") {
    return "正在生成空间效果图，完成后会自动更新。";
  }

  if (job.status === "SUCCEEDED" || job.status === "PARTIAL_READY") {
    return "正在为您打开结果页。";
  }

  if (job.status === "FAILED" || job.status === "EXPIRED") {
    return job.failure_summary ?? "可查看结果详情或重新选择户型。";
  }

  return "正在准备渲染资源，任务开始后会自动更新。";
}

function getWaitTone(status: RenderJobStatus): string {
  if (status === "SUCCEEDED") {
    return "success";
  }

  if (status === "PARTIAL_READY" || status === "EXPIRED") {
    return "warning";
  }

  if (status === "FAILED") {
    return "failed";
  }

  return "active";
}

function getRenderedSceneCountText(job: RenderJob): string {
  const total = job.scenes?.length ?? 0;

  if (job.status === "RENDERING" && total > 0) {
    const handledSceneCount = job.completed_scene_count + job.failed_scene_count;
    return `已处理 ${handledSceneCount}/${total} 个空间`;
  }

  if (isRenderJobResultReady(job.status) || isRenderJobFailed(job.status)) {
    return getSceneProgressText(job);
  }

  return "任务开始后会显示当前渲染空间";
}

function getCurrentSpaceText(job: RenderJob): string {
  if (job.status === "RENDERING") {
    return `当前空间：${getCurrentSpace(job)}`;
  }

  if (isRenderJobResultReady(job.status)) {
    return getSceneProgressText(job);
  }

  if (isRenderJobFailed(job.status)) {
    return "任务未继续生成";
  }

  return "等待渲染资源分配";
}

function isAtLeast(status: RenderJobStatus, statuses: RenderJobStatus[]): boolean {
  return statuses.includes(status);
}

function buildStageItems(status: RenderJobStatus): StageItem[] {
  const planDone = isAtLeast(status, [
    "PLAN_RESOLVED",
    "STRUCTURE_READY",
    "QUEUED",
    "RENDERING",
    "PARTIAL_READY",
    "SUCCEEDED",
    "FAILED",
    "EXPIRED",
  ]);
  const structureDone = isAtLeast(status, [
    "STRUCTURE_READY",
    "QUEUED",
    "RENDERING",
    "PARTIAL_READY",
    "SUCCEEDED",
    "FAILED",
    "EXPIRED",
  ]);
  const renderDone = isAtLeast(status, ["PARTIAL_READY", "SUCCEEDED"]);
  const renderEnded = isAtLeast(status, ["FAILED", "EXPIRED"]);
  const renderReached = renderDone || renderEnded;
  const qualityDone = status === "SUCCEEDED" || status === "PARTIAL_READY";

  function renderState(): StageState {
    if (renderDone) return "done";
    if (renderEnded) return "failed";
    if (structureDone) return "active";
    return "pending";
  }

  return [
    {
      label: "户型快照",
      state: planDone ? "done" : "active",
      statusText: planDone ? "已完成" : "进行中",
    },
    {
      label: "结构解析",
      state: structureDone ? "done" : planDone ? "active" : "pending",
      statusText: structureDone ? "已完成" : planDone ? "进行中" : "等待中",
    },
    {
      label: "AI渲染",
      state: renderState(),
      statusText: renderDone ? "已完成" : renderEnded ? "未完成" : structureDone ? "进行中" : "等待中",
    },
    {
      label: "质检优化",
      state: qualityDone ? "done" : renderReached ? "pending" : "pending",
      statusText: qualityDone ? "已完成" : "等待中",
    },
  ];
}

Page({
  data: {
    currentSpace: "当前空间",
    currentSpaceText: "等待渲染资源分配",
    errorMessage: "",
    jobId: "",
    loading: false,
    networkRetryCount: 0,
    progressStatusText: "准备渲染",
    progressText: "正在提交渲染任务",
    renderedSceneCountText: "任务开始后会显示当前渲染空间",
    stageItems: buildStageItems("CREATED"),
    stageProgressStyle: "width: 18%;",
    statusDetailText: "任务已提交",
    terminalActionVisible: false,
    waitBudgetExceeded: false,
    waitNote: "正在准备渲染资源，任务开始后会自动更新。",
    waitTitle: "正在为您生成理想的家",
    waitTone: "active",
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const jobId = options.jobId ? decodeURIComponent(options.jobId) : getLatestRenderJob()?.id ?? "";
    hasRedirected = false;
    waitStartedAt = Date.now();

    if (!jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    this.setData({ jobId });
    void this.pollJob();
    stopPolling();
    pollingTimer = setInterval(() => {
      void this.pollJob();
    }, env.pollingIntervalMs);
  },

  onUnload() {
    stopPolling();
  },

  async handleRefresh() {
    await this.pollJob();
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

  handleContinueWait() {
    waitStartedAt = Date.now();
    hasRedirected = false;
    this.setData({
      errorMessage: "",
      networkRetryCount: 0,
      terminalActionVisible: false,
      waitBudgetExceeded: false,
    });
    void this.pollJob();
    stopPolling();
    pollingTimer = setInterval(() => {
      void this.pollJob();
    }, env.pollingIntervalMs);
  },

  handleOpenTaskCenter() {
    wx.reLaunch({ url: "/pages/task-list/index" });
  },

  handleViewResult() {
    if (!this.data.jobId) {
      this.setData({ errorMessage: "暂时无法找到渲染任务" });
      return;
    }

    wx.redirectTo({
      url: `/pages/render-result/index?jobId=${encodeURIComponent(this.data.jobId)}`,
    });
  },

  handleChoosePlan() {
    wx.reLaunch({ url: "/pages/plan-search/index" });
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

  async pollJob() {
    const jobId = this.data.jobId;

    if (!jobId || hasRedirected || this.data.waitBudgetExceeded) {
      return;
    }

    if (waitStartedAt > 0 && Date.now() - waitStartedAt > env.renderWaitBudgetMs) {
      stopPolling();
      this.setData({
        currentSpaceText: "任务仍会在后台继续",
        errorMessage: "",
        loading: false,
        progressStatusText: "后台生成",
        progressText: "任务仍在后台生成",
        renderedSceneCountText: "可以稍后到任务中心查看",
        stageProgressStyle: "width: 96%;",
        statusDetailText: "耗时较长",
        terminalActionVisible: false,
        waitBudgetExceeded: true,
        waitNote: "网络或渲染耗时较长，任务仍会在后台继续。",
        waitTitle: "任务仍在生成",
        waitTone: "warning",
      });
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
        currentSpace: getCurrentSpace(job),
        currentSpaceText: getCurrentSpaceText(job),
        errorMessage: "",
        networkRetryCount: 0,
        progressStatusText: getWaitStatusTitle(job.status),
        progressText: getSceneProgressText(job),
        renderedSceneCountText: getRenderedSceneCountText(job),
        stageItems: buildStageItems(job.status),
        stageProgressStyle: getStageProgressStyle(job),
        statusDetailText: getWaitStatusDetail(job),
        terminalActionVisible: isRenderJobFailed(job.status),
        waitBudgetExceeded: false,
        waitNote: getWaitHeroNote(job),
        waitTitle: getWaitHeroTitle(job.status),
        waitTone: getWaitTone(job.status),
      });

      if (isRenderJobResultReady(job.status)) {
        hasRedirected = true;
        stopPolling();
        wx.redirectTo({
          url: `/pages/render-result/index?jobId=${encodeURIComponent(job.id)}`,
        });
        return;
      }

      if (isRenderJobFailed(job.status)) {
        stopPolling();
      }
    } catch (error) {
      const errorMessage = getErrorMessage(error, "任务状态刷新失败");

      this.setData({
        errorMessage,
        networkRetryCount: this.data.networkRetryCount + 1,
        progressStatusText: "网络波动",
        statusDetailText: "同步失败",
        terminalActionVisible: false,
        waitNote: errorMessage,
        waitTitle: "网络波动",
        waitTone: "warning",
      });
    } finally {
      this.setData({ loading: false });
    }
  },
});
