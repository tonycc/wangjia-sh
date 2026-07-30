import type { components } from "../../../../packages/api-client/src/generated/schema";

export type RenderAsset = components["schemas"]["RenderAsset"];
export type RenderJob = components["schemas"]["RenderJob"];
export type RenderJobStatus = components["schemas"]["RenderJobStatus"];
export type RenderScene = components["schemas"]["RenderScene"];
export type RenderSceneStatus = components["schemas"]["RenderSceneStatus"];
export type RenderStatusTone = "active" | "failed" | "neutral" | "success" | "warning";
export type RenderFailureCategory =
  | "capability"
  | "database"
  | "deadline"
  | "input"
  | "no_deliverable"
  | "provider"
  | "quality"
  | "storage"
  | "system";

export interface RenderStatusCopy {
  note: string;
  title: string;
  tone: RenderStatusTone;
}

export interface RenderFailureCopy extends RenderStatusCopy {
  category: RenderFailureCategory;
}

export type RenderResultKind =
  | "ai_result"
  | "recent_result"
  | "camera_preview"
  | "failed"
  | "pending";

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

export function getSelectedSceneAsset(scene?: RenderScene): RenderAsset | undefined {
  const assets = scene?.assets ?? [];
  return assets.find((asset) => asset.id === scene?.selected_asset_id)
    ?? assets.find((asset) => asset.status === "selected");
}

export function getSceneResultKind(
  scene: RenderScene,
  recentAsset?: RenderAsset,
): RenderResultKind {
  if (getSelectedSceneAsset(scene)) return "ai_result";
  if (recentAsset) return "recent_result";
  if (scene.result_state === "preview_only" || scene.camera_viewport?.preview_asset_id) {
    return "camera_preview";
  }
  if (scene.status === "FAILED" || scene.result_state === "failed") return "failed";
  return "pending";
}

export function getResultSourceLabel(kind: RenderResultKind): string {
  const labels: Record<RenderResultKind, string> = {
    ai_result: "AI 效果图",
    recent_result: "最近一次 AI 效果图",
    camera_preview: "机位预览",
    failed: "渲染失败",
    pending: "效果图生成中",
  };
  return labels[kind];
}

export function getShadowQualityText(scene: RenderScene): string {
  const quality = scene.shadow_quality;
  if (!quality || quality.status === "not_applicable") return "尚无质量报告";
  if (quality.status === "pending") return "质量检查排队中";
  if (quality.status === "partial") return "质量检查进行中";
  if (quality.decision === "FAIL") return "质量观察：发现待复核问题";
  if (quality.decision === "UNKNOWN") return "质量观察：证据不足";
  return "质量观察完成";
}

export function getSelectedRenderAssets(job: RenderJob): RenderAsset[] {
  return (job.scenes ?? [])
    .map((scene) => getSelectedSceneAsset(scene))
    .filter((asset): asset is RenderAsset => Boolean(asset));
}

export function getResultImageUrls(job: RenderJob): string[] {
  return getSelectedRenderAssets(job).map((asset) => asset.image_url);
}

function getFailureCategory(
  failureCode?: string | null,
  failureOrigin?: string | null,
  status?: RenderJobStatus,
): RenderFailureCategory {
  const code = failureCode?.toLowerCase() ?? "";
  const origin = failureOrigin?.toLowerCase() ?? "";

  if (status === "EXPIRED" || code.startsWith("deadline_") || code.includes("deadline")) {
    return "deadline";
  }

  if (code.startsWith("input_") || origin === "user") {
    return "input";
  }

  if (code.startsWith("capability_")) {
    return "capability";
  }

  if (code.startsWith("provider_") || origin === "provider") {
    return "provider";
  }

  if (code.startsWith("quality_")) {
    return "quality";
  }

  if (
    code === "system_automatic_recovery_exhausted" ||
    code === "system_candidate_selection_uncertain" ||
    code === "system_recovery_budget_exhausted"
  ) {
    return "no_deliverable";
  }

  if (code.startsWith("asset_") || code.startsWith("storage_") || origin === "storage") {
    return "storage";
  }

  if (code.startsWith("database_") || origin === "database") {
    return "database";
  }

  return code ? "system" : "no_deliverable";
}

function copyForFailureCategory(category: RenderFailureCategory): RenderFailureCopy {
  switch (category) {
    case "input":
      return {
        category,
        note: "请返回检查户型、空间或视角后重新生成。",
        title: "渲染信息需要调整",
        tone: "failed",
      };
    case "capability":
      return {
        category,
        note: "请调整空间或视角后重试，也可以稍后重新生成。",
        title: "当前渲染方式暂不支持",
        tone: "failed",
      };
    case "provider":
      return {
        category,
        note: "生成服务暂时繁忙，请稍后重新生成。",
        title: "生成服务暂时不可用",
        tone: "failed",
      };
    case "quality":
      return {
        category,
        note: "请调整空间或视角后重新生成。",
        title: "结果未通过质量检查",
        tone: "failed",
      };
    case "storage":
      return {
        category,
        note: "效果图未能安全保存，请稍后重新生成。",
        title: "效果图保存失败",
        tone: "failed",
      };
    case "database":
      return {
        category,
        note: "任务状态未能保存，请稍后刷新或重新生成。",
        title: "任务状态保存失败",
        tone: "failed",
      };
    case "deadline":
      return {
        category,
        note: "本次生成耗时超过限制，请稍后重新生成。",
        title: "生成超时",
        tone: "warning",
      };
    case "no_deliverable":
      return {
        category,
        note: "本次没有通过质量检查的可交付结果，请调整视角后重新生成。",
        title: "暂无可交付结果",
        tone: "failed",
      };
    default:
      return {
        category,
        note: "任务未能完成，请稍后刷新或重新生成。",
        title: "生成失败",
        tone: "failed",
      };
  }
}

export function getSceneFailureCopy(
  scene?: RenderScene,
  status?: RenderJobStatus,
): RenderFailureCopy {
  return copyForFailureCategory(
    getFailureCategory(scene?.failure_code, scene?.failure_origin, status),
  );
}

export function getRenderFailureCopy(job: RenderJob): RenderFailureCopy {
  const failedScene = (job.scenes ?? []).find(
    (scene) => scene.status === "FAILED" && Boolean(scene.failure_code),
  ) ?? (job.scenes ?? []).find((scene) => scene.status === "FAILED");

  return getSceneFailureCopy(failedScene, job.status);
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
  const assetCount = getSelectedRenderAssets(job).length;

  if (isRenderJobInProgress(job.status)) {
    return {
      note: "任务仍在生成，可以继续等待或稍后回到任务中心查看。",
      title: "任务仍在生成",
      tone: "active",
    };
  }

  if (job.status === "FAILED") {
    return getRenderFailureCopy(job);
  }

  if (job.status === "EXPIRED") {
    return getRenderFailureCopy(job);
  }

  if (assetCount === 0) {
    return copyForFailureCategory("no_deliverable");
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
