import {
  getErrorMessage,
  getLatestRenderJob,
  getRenderJob,
  saveLatestRenderJob,
} from "../../services/api";
import { env } from "../../config/env";
import type { RenderJob, RenderJobStatus } from "../../models/render";
import {
  getRenderJobStatusText,
  getSceneProgressText,
  getWaitStatusCopy,
  isRenderJobFailed,
  isRenderJobResultReady,
} from "../../models/render";
import { guardProtectedPage } from "../../services/session";

let pollingTimer: number | null = null;
let hasRedirected = false;
let waitStartedAt = 0;

type StageState = "active" | "done" | "pending";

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

const STATUS_PROGRESS: Record<RenderJobStatus, number> = {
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
const RENDERING_PROGRESS_BASE = STATUS_PROGRESS.RENDERING;
const RENDERING_PROGRESS_RANGE = 34;

function stopPolling(): void {
  if (pollingTimer !== null) {
    clearInterval(pollingTimer);
    pollingTimer = null;
  }
}

function getRoomText(roomType?: string): string {
  if (!roomType) {
    return "客厅";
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

function getProgressPercent(job: RenderJob): number {
  const total = job.scenes?.length ?? 0;

  if (job.status === "RENDERING" && total > 0) {
    const completedSceneCount = job.completed_scene_count + job.failed_scene_count;
    const renderingProgress =
      RENDERING_PROGRESS_BASE + (completedSceneCount / total) * RENDERING_PROGRESS_RANGE;
    return Math.min(96, Math.round(renderingProgress));
  }

  return STATUS_PROGRESS[job.status];
}

function isProgressPercentVisible(status: RenderJobStatus): boolean {
  return status === "RENDERING" || status === "PARTIAL_READY" || status === "SUCCEEDED";
}

function getProgressPrimaryText(job: RenderJob): string {
  if (isProgressPercentVisible(job.status)) {
    return `${getProgressPercent(job)}%`;
  }

  return getRenderJobStatusText(job.status);
}

function getProgressLabelText(job: RenderJob): string {
  if (job.status === "CREATED") {
    return "任务已提交";
  }

  if (job.status === "PLAN_RESOLVED") {
    return "正在解析结构";
  }

  if (job.status === "STRUCTURE_READY" || job.status === "QUEUED") {
    return "等待渲染资源";
  }

  if (job.status === "RENDERING") {
    return getSceneProgressText(job);
  }

  return getRenderJobStatusText(job.status);
}

function getProgressMeterStyle(job: RenderJob): string {
  return `width: ${getProgressPercent(job)}%;`;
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
  const renderDone = isAtLeast(status, ["PARTIAL_READY", "SUCCEEDED", "FAILED", "EXPIRED"]);
  const qualityDone = status === "SUCCEEDED" || status === "PARTIAL_READY";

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
      label: "AI 渲染中",
      state: renderDone ? "done" : structureDone ? "active" : "pending",
      statusText: renderDone ? "已完成" : structureDone ? "进行中" : "等待中",
    },
    {
      label: "质检优化",
      state: qualityDone ? "done" : renderDone ? "active" : "pending",
      statusText: qualityDone ? "已完成" : renderDone ? "进行中" : "等待中",
    },
  ];
}

Page({
  data: {
    currentSpace: "客厅",
    currentSpaceText: "等待渲染资源分配",
    errorMessage: "",
    jobId: "",
    loading: false,
    networkRetryCount: 0,
    progressLabelText: "任务已提交",
    progressMeterStyle: "width: 18%;",
    progressPercent: 18,
    progressPercentVisible: false,
    progressPrimaryText: "已创建",
    progressText: "正在提交渲染任务",
    stageItems: buildStageItems("CREATED"),
    statusText: "已创建",
    terminalActionVisible: false,
    waitBudgetExceeded: false,
    waitNote: "预计剩余 3 分钟",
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
        errorMessage: "",
        loading: false,
        progressLabelText: "后台继续生成",
        progressMeterStyle: "width: 96%;",
        progressPercentVisible: false,
        progressPrimaryText: "生成中",
        progressText: "任务仍在后台生成",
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
      const statusCopy = getWaitStatusCopy(job.status);

      this.setData({
        currentSpace: getCurrentSpace(job),
        currentSpaceText: getCurrentSpaceText(job),
        errorMessage: "",
        networkRetryCount: 0,
        progressLabelText: getProgressLabelText(job),
        progressMeterStyle: getProgressMeterStyle(job),
        progressPercent: getProgressPercent(job),
        progressPercentVisible: isProgressPercentVisible(job.status),
        progressPrimaryText: getProgressPrimaryText(job),
        progressText: getSceneProgressText(job),
        stageItems: buildStageItems(job.status),
        statusText: getRenderJobStatusText(job.status),
        terminalActionVisible: isRenderJobFailed(job.status),
        waitBudgetExceeded: false,
        waitNote: statusCopy.note,
        waitTitle: statusCopy.title,
        waitTone: statusCopy.tone,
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
