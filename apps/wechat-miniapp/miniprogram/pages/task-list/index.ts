import {
  getErrorMessage,
  listUserRenderJobs,
  type RenderJobListItem,
} from "../../services/api";
import type { RenderJobStatus } from "../../models/render";
import { getRenderJobStatusText } from "../../models/render";
import { getSession } from "../../services/session";

type TaskFilter = "all" | "running" | "done" | "failed";

interface FilterItem {
  key: TaskFilter;
  label: string;
}

interface TaskListItemView {
  id: string;
  title: string;
  metaText: string;
  styleText: string;
  progressText: string;
  status: RenderJobStatus;
  statusText: string;
  statusTone: string;
  updatedText: string;
  canViewResult: boolean;
}

const FILTERS: FilterItem[] = [
  { key: "all", label: "全部" },
  { key: "running", label: "进行中" },
  { key: "done", label: "已完成" },
  { key: "failed", label: "失败" },
];

const RUNNING_STATUSES: RenderJobStatus[] = [
  "CREATED",
  "PLAN_RESOLVED",
  "STRUCTURE_READY",
  "QUEUED",
  "RENDERING",
];
const DONE_STATUSES: RenderJobStatus[] = ["SUCCEEDED", "PARTIAL_READY"];
const FAILED_STATUSES: RenderJobStatus[] = ["FAILED", "EXPIRED"];

function formatDate(value?: string | null): string {
  if (!value) {
    return "刚刚更新";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "刚刚更新";
  }

  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  const hour = `${date.getHours()}`.padStart(2, "0");
  const minute = `${date.getMinutes()}`.padStart(2, "0");
  return `${month}-${day} ${hour}:${minute}`;
}

function getStatusTone(status: RenderJobStatus): string {
  if (DONE_STATUSES.includes(status)) {
    return "done";
  }

  if (FAILED_STATUSES.includes(status)) {
    return "failed";
  }

  return "running";
}

function matchesFilter(job: RenderJobListItem, filter: TaskFilter): boolean {
  if (filter === "all") {
    return true;
  }

  if (filter === "running") {
    return RUNNING_STATUSES.includes(job.status);
  }

  if (filter === "done") {
    return DONE_STATUSES.includes(job.status);
  }

  return FAILED_STATUSES.includes(job.status);
}

function toTaskView(job: RenderJobListItem): TaskListItemView {
  const title = job.floor_plan_snapshot?.name ?? "未命名户型";
  const communityName = job.floor_plan_snapshot?.community_name ?? "未知小区";
  const roomSummary = job.floor_plan_snapshot?.room_summary ?? "户型信息待同步";
  const styleName = job.style_template?.name ?? "装修风格待同步";
  const progressText =
    job.status === "SUCCEEDED" || job.status === "PARTIAL_READY"
      ? `${job.completed_scene_count} 个空间已完成`
      : `${job.completed_scene_count} 个完成，${job.failed_scene_count} 个待处理`;

  return {
    id: job.id,
    title,
    metaText: `${communityName} · ${roomSummary}`,
    styleText: styleName,
    progressText,
    status: job.status,
    statusText: getRenderJobStatusText(job.status),
    statusTone: getStatusTone(job.status),
    updatedText: formatDate(job.updated_at ?? job.created_at),
    canViewResult: DONE_STATUSES.includes(job.status),
  };
}

Page({
  data: {
    activeFilter: "all" as TaskFilter,
    emptyText: "暂无任务",
    errorMessage: "",
    filters: FILTERS,
    jobs: [] as TaskListItemView[],
    loading: false,
    rawJobs: [] as RenderJobListItem[],
    showLoginSheet: false,
  },

  onLoad() {
    void this.loadJobs();
  },

  onShow() {
    if (this.data.rawJobs.length > 0) {
      return;
    }

    void this.loadJobs();
  },

  handleFilterTap(event: WechatMiniprogram.TouchEvent) {
    const activeFilter = String(event.currentTarget.dataset.filter ?? "all") as TaskFilter;
    this.setData({ activeFilter }, () => {
      this.applyFilter();
    });
  },

  async handleRefresh() {
    await this.loadJobs();
  },

  async onPullDownRefresh() {
    try {
      await this.handleRefresh();
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  handleOpenTask(event: WechatMiniprogram.TouchEvent) {
    const jobId = String(event.currentTarget.dataset.jobId ?? "");
    const canViewResult = String(event.currentTarget.dataset.canViewResult) === "true";

    if (!jobId) {
      this.setData({ errorMessage: "请选择一个任务" });
      return;
    }

    wx.navigateTo({
      url: canViewResult
        ? `/pages/render-result/index?jobId=${encodeURIComponent(jobId)}`
        : `/pages/task-detail/index?jobId=${encodeURIComponent(jobId)}`,
    });
  },

  handleCreateTask() {
    if (!getSession()) {
      this.setData({ showLoginSheet: true });
      return;
    }

    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleLoginSuccess() {
    this.setData({ showLoginSheet: false });
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleLoginClose() {
    this.setData({ showLoginSheet: false });
  },

  async loadJobs() {
    this.setData({
      errorMessage: "",
      loading: true,
    });

    try {
      const rawJobs = await listUserRenderJobs();
      this.setData({ rawJobs }, () => {
        this.applyFilter();
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "任务中心加载失败"),
        jobs: [],
        rawJobs: [],
      });
    } finally {
      this.setData({ loading: false });
    }
  },

  applyFilter() {
    const jobs = this.data.rawJobs
      .filter((job) => matchesFilter(job, this.data.activeFilter))
      .map(toTaskView);

    this.setData({
      emptyText: this.data.activeFilter === "all" ? "暂无任务" : "当前筛选下暂无任务",
      jobs,
    });
  },
});
