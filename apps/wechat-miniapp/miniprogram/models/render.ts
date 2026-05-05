import type { components } from "../../../../packages/api-client/src/generated/schema";

export type RenderAsset = components["schemas"]["RenderAsset"];
export type RenderJob = components["schemas"]["RenderJob"];
export type RenderJobStatus = components["schemas"]["RenderJobStatus"];
export type RenderScene = components["schemas"]["RenderScene"];
export type RenderSceneStatus = components["schemas"]["RenderSceneStatus"];

export const RENDER_JOB_STATUS_TEXT: Record<RenderJobStatus, string> = {
  CREATED: "已创建",
  EXPIRED: "已过期",
  FAILED: "生成失败",
  PARTIAL_READY: "部分完成",
  PLAN_RESOLVED: "户型已解析",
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

export function isRenderJobReadyOrTerminal(status: RenderJobStatus): boolean {
  return READY_OR_TERMINAL_STATUSES.includes(status);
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
