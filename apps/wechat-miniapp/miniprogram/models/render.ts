import type { components } from "../../../../packages/api-client/src/generated/schema";

export type RenderAsset = components["schemas"]["RenderAsset"];
export type RenderJob = components["schemas"]["RenderJob"];
export type RenderJobStatus = components["schemas"]["RenderJobStatus"];
export type RenderScene = components["schemas"]["RenderScene"];
export type RenderSceneStatus = components["schemas"]["RenderSceneStatus"];
export type RenderStatusTone = "active" | "failed" | "neutral" | "success" | "warning";

export interface RenderStatusCopy {
  note: string;
  title: string;
  tone: RenderStatusTone;
}

export const RENDER_JOB_STATUS_TEXT: Record<RenderJobStatus, string> = {
  CREATED: "已创建",
  EXPIRED: "已过期",
  FAILED: "生成失败",
  PARTIAL_READY: "部分完成",
  PLAN_RESOLVED: "户型已解析",
  QUEUED: "排队中",
  RENDERING: "生成中",
  STRUCTURE_READY: "空间结构已就绪",
  SUCCEEDED: "生成完成",
};

export const RENDER_SCENE_STATUS_TEXT: Record<RenderSceneStatus, string> = {
  FAILED: "失败",
  PENDING: "等待中",
  RENDERING: "生成中",
  SUCCEEDED: "完成",
};

const READY_OR_TERMINAL_STATUSES: RenderJobStatus[] = [
  "PARTIAL_READY",
  "SUCCEEDED",
  "FAILED",
  "EXPIRED",
];

export const WAITING_RENDER_STATUSES: RenderJobStatus[] = [
  "CREATED",
  "PLAN_RESOLVED",
  "STRUCTURE_READY",
  "QUEUED",
  "RENDERING",
];

export const RESULT_READY_STATUSES: RenderJobStatus[] = ["PARTIAL_READY", "SUCCEEDED"];

export const FAILED_RENDER_STATUSES: RenderJobStatus[] = ["FAILED", "EXPIRED"];

export function isRenderJobReadyOrTerminal(status: RenderJobStatus): boolean {
  return READY_OR_TERMINAL_STATUSES.includes(status);
}

export function isRenderJobInProgress(status: RenderJobStatus): boolean {
  return WAITING_RENDER_STATUSES.includes(status);
}

export function isRenderJobResultReady(status: RenderJobStatus): boolean {
  return RESULT_READY_STATUSES.includes(status);
}

export function isRenderJobFailed(status: RenderJobStatus): boolean {
  return FAILED_RENDER_STATUSES.includes(status);
}

export function getRenderAssets(job: RenderJob): RenderAsset[] {
  return (job.scenes ?? []).flatMap((scene) => scene.assets ?? []);
}

export function getResultImageUrls(job: RenderJob): string[] {
  return getRenderAssets(job).map((asset) => asset.image_url);
}

export function getSceneProgressText(job: RenderJob): string {
  const total = job.scenes?.length ?? 0;

  if (total === 0) {
    return "等待生成场景";
  }

  return `${job.completed_scene_count}/${total} 个空间已完成`;
}

export function getSceneStatusText(scene: RenderScene): string {
  return RENDER_SCENE_STATUS_TEXT[scene.status];
}

export function getRenderJobStatusText(status: RenderJobStatus): string {
  return RENDER_JOB_STATUS_TEXT[status];
}

export function getWaitStatusCopy(status: RenderJobStatus): RenderStatusCopy {
  switch (status) {
    case "CREATED":
      return {
        note: "我们已收到您的渲染请求，正在排队创建任务。",
        title: "正在创建任务",
        tone: "active",
      };
    case "PLAN_RESOLVED":
      return {
        note: "正在识别户型结构，稍后会进入空间渲染。",
        title: "正在解析户型",
        tone: "active",
      };
    case "STRUCTURE_READY":
      return {
        note: "空间结构已准备好，正在等待渲染 worker 接收任务。",
        title: "等待渲染资源",
        tone: "active",
      };
    case "QUEUED":
      return {
        note: "任务已进入渲染队列，worker 接收后会开始生成效果图。",
        title: "任务排队中",
        tone: "active",
      };
    case "RENDERING":
      return {
        note: "正在生成效果图，完成后会自动跳转结果页。",
        title: "正在生成效果图",
        tone: "active",
      };
    case "PARTIAL_READY":
      return {
        note: "已有部分空间完成生成，可以先查看当前结果。",
        title: "部分空间渲染成功",
        tone: "warning",
      };
    case "SUCCEEDED":
      return {
        note: "全部空间渲染完成，正在为您打开结果页。",
        title: "全部空间渲染完成",
        tone: "success",
      };
    case "FAILED":
      return {
        note: "本次任务未能生成可用结果，可以查看详情或重新选择。",
        title: "生成失败",
        tone: "failed",
      };
    case "EXPIRED":
      return {
        note: "任务长时间未完成，建议重新选择户型或稍后再试。",
        title: "任务已过期",
        tone: "warning",
      };
    default:
      return {
        note: "正在同步任务状态，请稍后刷新。",
        title: getRenderJobStatusText(status),
        tone: "neutral",
      };
  }
}

export function getResultStatusCopy(job: RenderJob): RenderStatusCopy {
  const assetCount = getRenderAssets(job).length;

  if (isRenderJobInProgress(job.status)) {
    return {
      note: "任务仍在生成，可以继续等待或稍后回到任务中心查看。",
      title: "任务仍在生成",
      tone: "active",
    };
  }

  if (job.status === "FAILED") {
    return {
      note: job.failure_summary ?? "本次任务未能生成可用结果，可以重新选择或提交咨询。",
      title: "生成失败",
      tone: "failed",
    };
  }

  if (job.status === "EXPIRED") {
    return {
      note: job.failure_summary ?? "任务长时间未完成，建议重新选择户型或重新生成。",
      title: "任务已过期",
      tone: "warning",
    };
  }

  if (assetCount === 0) {
    return {
      note: "当前任务暂未返回可展示图片，请刷新结果或稍后到任务中心查看。",
      title: "暂无可展示的结果图",
      tone: "warning",
    };
  }

  if (job.status === "SUCCEEDED") {
    return {
      note: getSceneProgressText(job),
      title: "全部空间渲染完成",
      tone: "success",
    };
  }

  if (job.status === "PARTIAL_READY") {
    return {
      note: `${getSceneProgressText(job)}，可以先查看已完成空间。`,
      title: "部分空间渲染成功",
      tone: "warning",
    };
  }

  return {
    note: getSceneProgressText(job),
    title: getRenderJobStatusText(job.status),
    tone: "neutral",
  };
}
