import type { DesignAssetArtifact } from "../../api/client";

export function assetStatusLabel(status: string) {
  return ({
    draft: "草稿",
    active: "已发布",
    retired: "已下线",
    blocked: "已阻断",
  } as Record<string, string>)[status] || status;
}

export function assetStatusClass(status: string) {
  return status === "active" ? "success" : status === "draft" ? "pending" : "closed";
}

export function derivationStatusLabel(status: string) {
  return ({
    not_started: "未开始",
    queued: "已排队",
    inspecting: "检查源文件",
    normalizing: "标准化",
    deriving: "生成产物",
    validating: "自动检查",
    awaiting_review: "已完成",
    succeeded: "已完成",
    completed: "已完成",
    processing: "处理中",
    failed: "失败",
  } as Record<string, string>)[status] || status;
}

export function derivationStatusClass(status: string) {
  if (["awaiting_review", "succeeded", "completed"].includes(status)) return "success";
  if (status === "failed") return "failed";
  if (status === "not_started") return "closed";
  return "processing";
}

export function derivationProgress(status: string) {
  const order = ["inspecting", "normalizing", "deriving", "validating"];
  const labels = ["检查源文件", "标准化", "生成产物", "自动检查"];
  if (status === "queued") return { index: -1, label: "等待转换 Worker", total: labels.length };
  const index = order.indexOf(status);
  if (index === -1) return null;
  return { index, label: labels[index], total: labels.length };
}

export function qualityLabel(status: string) {
  return ({
    pending: "待审核",
    passed: "已通过",
    failed: "未通过",
  } as Record<string, string>)[status] || status;
}

export function qualityStatusClass(status: string) {
  if (status === "passed") return "success";
  if (status === "failed") return "failed";
  return "pending";
}

export function jobStageLabel(stage: string) {
  return ({
    queued: "等待转换 Worker",
    downloading: "下载源对象",
    extracting: "安全解包",
    converting: "模型转换",
    uploading: "上传派生产物",
    finalizing: "登记产物证据",
    inspecting: "检查源文件",
    normalizing: "标准化坐标与材质",
    deriving: "生成用途产物",
    validating: "检查大小与质量",
    awaiting_review: "自动派生完成",
    completed: "已完成",
    failed: "失败",
  } as Record<string, string>)[stage] || stage;
}

export function jobResultLabel(status: string) {
  if (status === "queued") return "任务已登记，等待转换 Worker 消费";
  if (["awaiting_review", "succeeded", "completed"].includes(status)) {
    return "派生产物已生成并登记";
  }
  return "暂无错误";
}

export function artifactPurposeLabel(purpose: string) {
  return ({
    canonical: "标准化主模型",
    plan_2d: "2D 平面图",
    preview_lod1: "小程序标准预览",
    preview_lod2: "小程序轻量预览",
    ai_control: "AI 控制模型",
    appearance_ref: "外观参考图",
  } as Record<string, string>)[purpose] || purpose;
}

export function artifactPreviewLabel(artifact: DesignAssetArtifact) {
  if (artifact.purpose === "preview_lod1") return "3D 标准预览";
  if (artifact.purpose === "preview_lod2") return "3D 轻量预览";
  const variants: Record<string, string> = {
    iso: "外观·等轴测",
    front: "外观·正面",
    right: "外观·右侧",
    back: "外观·背面",
    left: "外观·左侧",
    top: "外观·俯视",
  };
  return variants[artifact.variant] || `外观·${artifact.variant}`;
}

export function artifactMetricLabel(artifact: DesignAssetArtifact) {
  const metrics: string[] = [];
  if (artifact.triangle_count != null) metrics.push(`${artifact.triangle_count.toLocaleString()} 三角面`);
  if (artifact.material_count != null) metrics.push(`${artifact.material_count} 材质`);
  if (artifact.draw_call_count != null) metrics.push(`${artifact.draw_call_count} Draw Call`);
  if (artifact.max_texture_edge_px != null) {
    metrics.push(`贴图最长边 ${artifact.max_texture_edge_px}px`);
  }
  if (artifact.max_image_edge_px != null) {
    metrics.push(`图片最长边 ${artifact.max_image_edge_px}px`);
  }
  return metrics.join(" · ") || "无额外复杂度指标";
}

export function formatByteSize(size?: number | null) {
  if (!size) return "—";
  if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MiB`;
  return `${Math.max(1, Math.round(size / 1024))} KiB`;
}

export function formatMillimeters(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

export function formatDateTime(value: string) {
  return value ? value.replace("T", " ").replace("Z", "").slice(0, 16) : "—";
}

export function sourceMimeType(file: File) {
  const name = file.name.toLowerCase();
  if (name.endsWith(".zip")) return "application/zip";
  if (name.endsWith(".obj")) return "model/obj";
  return "application/octet-stream";
}

export function createSourceUploadIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `source-${crypto.randomUUID()}`;
  }
  return `source-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
