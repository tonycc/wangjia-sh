import type { components } from "../../../../packages/api-client/src/generated/schema";
import { apiRequest } from "./client";

type Schemas = components["schemas"];

export const PRODUCT_LISTING_BIZ_TYPE = "material_product_listing";

export type WorkflowDefinition = Schemas["WorkflowDefinitionResponse"];
export type WorkflowRoleOption = Schemas["WorkflowRoleOption"];
export type WorkflowNode = Schemas["WorkflowNodeResponse"];
export type WorkflowNodeInput = Schemas["WorkflowNodeInput"];
export type UpdateWorkflowDefinitionInput = Schemas["UpdateWorkflowDefinitionRequest"];
export type CreateWorkflowDefinitionInput = Schemas["CreateWorkflowDefinitionRequest"];
export type WorkflowDefinitionList = Schemas["WorkflowDefinitionListResponse"];
export type WorkflowDefinitionListItem = Schemas["WorkflowDefinitionListItem"];
export type WorkflowScope = Schemas["WorkflowScope"];
export type WorkflowScopeOption = Schemas["WorkflowScopeOption"];
export type WorkflowNodeApprover = Schemas["WorkflowNodeApprover"];
export type WorkflowUserOption = Schemas["WorkflowUserOption"];
export type WorkflowAssigneeMode = NonNullable<Schemas["WorkflowInstanceSummary"]["assignee_mode"]>;
export type WorkflowInstanceSummary = Schemas["WorkflowInstanceSummary"];
export type WorkflowInstanceDetail = Schemas["WorkflowInstanceDetail"];
export type WorkflowInstanceStatus = WorkflowInstanceSummary["status"];
export type WorkflowItem = Schemas["WorkflowItemResponse"];
export type WorkflowItemStatus = WorkflowItem["item_status"];
export type WorkflowAction = Schemas["WorkflowActionResponse"];
export type WorkflowStep = Schemas["WorkflowStepProgress"];
export type WorkflowTaskListResponse = Schemas["WorkflowTaskListResponse"];
export type WorkflowInFlightListResponse = Schemas["WorkflowInFlightListResponse"];
export type BatchTaskActionResponse = Schemas["BatchTaskActionResponse"];
export type RejectedItemInput = Schemas["RejectedItemInput"];
export type WorkflowTaskTab = "pending" | "handled" | "all";
export type WorkflowSourceKind = "import" | "manual" | "resubmit";

/** 实例 `summary` 中由物料处理器写入的批次摘要（后端为宽松字典，这里收窄为已知字段） */
export interface ProductBatchSummary {
  batch_no: string | null;
  source_kind: WorkflowSourceKind | null;
  source_party_id: string | null;
  source_party_name: string | null;
  import_batch_no: string | null;
  product_count: number | null;
  sample_names: string[];
}

/** 明细 `snapshot`：提审时冻结的产品字段 + 实时补充的图片与审批状态 */
export interface ProductItemSnapshot {
  name: string;
  code: string | null;
  model: string | null;
  brand_name: string | null;
  category_name: string | null;
  specs: string | null;
  unit: string | null;
  price: string | null;
  valid_until: string | null;
  is_delivery_standard: boolean | null;
  is_centralized: boolean | null;
  remark: string | null;
  image_url: string | null;
  approval_status: string | null;
}

function text(value: unknown): string | null {
  if (typeof value === "string") return value;
  if (typeof value === "number") return String(value);
  return null;
}

function nullableBoolean(value: unknown): boolean | null {
  return typeof value === "boolean" ? value : null;
}

export function readBatchSummary(summary: Record<string, unknown> | undefined): ProductBatchSummary {
  const raw = summary ?? {};
  const kind = text(raw.source_kind);
  return {
    batch_no: text(raw.batch_no),
    source_kind: kind === "import" || kind === "manual" || kind === "resubmit" ? kind : null,
    source_party_id: text(raw.source_party_id),
    source_party_name: text(raw.source_party_name),
    import_batch_no: text(raw.import_batch_no),
    product_count: typeof raw.product_count === "number" ? raw.product_count : null,
    sample_names: Array.isArray(raw.sample_names)
      ? raw.sample_names.filter((name): name is string => typeof name === "string")
      : [],
  };
}

export function readItemSnapshot(snapshot: Record<string, unknown> | undefined): ProductItemSnapshot {
  const raw = snapshot ?? {};
  return {
    name: text(raw.name) ?? "-",
    code: text(raw.code),
    model: text(raw.model),
    brand_name: text(raw.brand_name),
    category_name: text(raw.category_name),
    specs: text(raw.specs),
    unit: text(raw.unit),
    price: text(raw.price),
    valid_until: text(raw.valid_until),
    is_delivery_standard: nullableBoolean(raw.is_delivery_standard),
    is_centralized: nullableBoolean(raw.is_centralized),
    remark: text(raw.remark),
    image_url: text(raw.image_url),
    approval_status: text(raw.approval_status),
  };
}

// ---------------------------------------------------------------------------
// 流程定义与在途监控（企业管理员）
// ---------------------------------------------------------------------------
export function listWorkflowDefinitions(bizType = PRODUCT_LISTING_BIZ_TYPE): Promise<WorkflowDefinitionList> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/workflows/definitions",
    query: { biz_type: bizType },
  });
}

export function getWorkflowDefinition(definitionId: string): Promise<WorkflowDefinition> {
  return apiRequest({
    method: "GET",
    path: `/api/v1/workflows/definitions/${encodeURIComponent(definitionId)}`,
  });
}

/** 默认流程：列表首项固定为默认流程（适用范围为空） */
export async function getDefaultWorkflowDefinition(
  bizType = PRODUCT_LISTING_BIZ_TYPE,
): Promise<WorkflowDefinition> {
  const list = await listWorkflowDefinitions(bizType);
  const fallback = list.items.find((item) => !item.scope) ?? list.items[0];
  return getWorkflowDefinition(fallback.id);
}

export function updateWorkflowDefinition(
  definitionId: string,
  body: UpdateWorkflowDefinitionInput,
): Promise<WorkflowDefinition> {
  return apiRequest({
    body,
    method: "PUT",
    path: `/api/v1/workflows/definitions/${encodeURIComponent(definitionId)}`,
  });
}

export function createWorkflowDefinition(body: CreateWorkflowDefinitionInput): Promise<WorkflowDefinition> {
  return apiRequest({ body, method: "POST", path: "/api/v1/workflows/definitions" });
}

export function deleteWorkflowDefinition(definitionId: string): Promise<WorkflowDefinitionList> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/workflows/definitions/${encodeURIComponent(definitionId)}`,
  });
}

export function listWorkflowScopeOptions(
  bizType = PRODUCT_LISTING_BIZ_TYPE,
): Promise<Schemas["WorkflowScopeOptionListResponse"]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/workflows/definitions/scope-options",
    query: { biz_type: bizType, scope_type: "brand_party" },
  });
}

export interface InFlightParams {
  keyword?: string;
  page?: number;
  page_size?: number;
}

export function listInFlightInstances(
  params: InFlightParams = {},
  bizType = PRODUCT_LISTING_BIZ_TYPE,
): Promise<WorkflowInFlightListResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/workflows/instances/in-flight",
    query: {
      biz_type: bizType,
      keyword: params.keyword || undefined,
      page: params.page ? String(params.page) : undefined,
      page_size: params.page_size ? String(params.page_size) : undefined,
    },
  });
}

export function reassignWorkflowTask(
  taskId: string,
  body: { assignee_role_id: string; assignee_user_ids?: string[]; comment?: string | null },
): Promise<WorkflowInstanceDetail> {
  return apiRequest({
    body,
    method: "POST",
    path: `/api/v1/workflows/tasks/${encodeURIComponent(taskId)}/reassign`,
  });
}

// ---------------------------------------------------------------------------
// 审核工作台与审批动作
// ---------------------------------------------------------------------------
export interface WorkflowTaskParams {
  tab?: WorkflowTaskTab;
  keyword?: string;
  source_kind?: WorkflowSourceKind | "";
  source_party_id?: string;
  page?: number;
  page_size?: number;
}

export function listWorkflowTasks(
  params: WorkflowTaskParams = {},
  bizType = PRODUCT_LISTING_BIZ_TYPE,
): Promise<WorkflowTaskListResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/workflows/tasks",
    query: {
      biz_type: bizType,
      tab: params.tab,
      keyword: params.keyword || undefined,
      source_kind: params.source_kind || undefined,
      source_party_id: params.source_party_id || undefined,
      page: params.page ? String(params.page) : undefined,
      page_size: params.page_size ? String(params.page_size) : undefined,
    },
  });
}

export function getWorkflowInstance(
  instanceId: string,
  params: { item_status?: WorkflowItemStatus; keyword?: string } = {},
): Promise<WorkflowInstanceDetail> {
  return apiRequest({
    method: "GET",
    path: `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}`,
    query: {
      item_status: params.item_status,
      keyword: params.keyword || undefined,
    },
  });
}

export function approveWorkflowTask(
  taskId: string,
  body: { comment?: string | null; rejected_items?: RejectedItemInput[] },
): Promise<WorkflowInstanceDetail> {
  return apiRequest({
    body: { comment: body.comment ?? null, rejected_items: body.rejected_items ?? [] },
    method: "POST",
    path: `/api/v1/workflows/tasks/${encodeURIComponent(taskId)}/approve`,
  });
}

export function rejectWorkflowTask(taskId: string, comment: string): Promise<WorkflowInstanceDetail> {
  return apiRequest({
    body: { comment },
    method: "POST",
    path: `/api/v1/workflows/tasks/${encodeURIComponent(taskId)}/reject`,
  });
}

export function batchWorkflowTaskAction(body: {
  task_ids: string[];
  action: "approve" | "reject";
  comment?: string | null;
}): Promise<BatchTaskActionResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/workflows/tasks/batch-action",
  });
}

export function withdrawWorkflowInstance(
  instanceId: string,
  comment?: string | null,
): Promise<WorkflowInstanceDetail> {
  return apiRequest({
    body: { comment: comment ?? null },
    method: "POST",
    path: `/api/v1/workflows/instances/${encodeURIComponent(instanceId)}/withdraw`,
  });
}

// ---------------------------------------------------------------------------
// 展示辅助
// ---------------------------------------------------------------------------
export const SOURCE_KIND_LABELS: Record<WorkflowSourceKind, string> = {
  import: "模板导入",
  manual: "手工维护",
  resubmit: "驳回重提",
};

export const INSTANCE_STATUS_META: Record<WorkflowInstanceStatus, { label: string; tone: string }> = {
  pending: { label: "审核中", tone: "processing" },
  approved: { label: "全部通过", tone: "success" },
  partially_approved: { label: "部分通过", tone: "pending" },
  rejected: { label: "整批驳回", tone: "failed" },
  withdrawn: { label: "已撤回", tone: "closed" },
};

export const ITEM_STATUS_META: Record<WorkflowItemStatus, { label: string; tone: string }> = {
  pending: { label: "待审", tone: "processing" },
  approved: { label: "已通过", tone: "success" },
  rejected: { label: "已驳回", tone: "failed" },
  withdrawn: { label: "已撤回", tone: "closed" },
};

export const ACTION_LABELS: Record<WorkflowAction["action"], string> = {
  submit: "提交审核",
  resubmit: "重新提交",
  auto_approve: "免审通过",
  approve: "审核通过",
  reject: "驳回",
  withdraw: "撤回",
  reassign: "转交",
};

const UNIT_LABELS: Record<string, string> = {
  piece: "件",
  set: "套",
  m: "米",
  m2: "平方米",
  box: "箱",
};

export function unitLabel(unit?: string | null): string {
  if (!unit) return "";
  return UNIT_LABELS[unit] ?? unit;
}

/** 指定人员摘要：「指定 张三、李四」，超过 2 人显示「指定 张三等 3 人」 */
export function designatedText(names: string[] = []): string {
  if (names.length === 0) return "";
  return names.length > 2 ? `指定 ${names[0]}等 ${names.length} 人` : `指定 ${names.join("、")}`;
}

/** 待办派发说明：角色名，指定人员时追加人员摘要；fallback（指定人员已失效）只显示角色 */
export function assigneeCaption(
  roleName: string | null | undefined,
  mode: WorkflowAssigneeMode | null | undefined,
  names: string[] = [],
): string {
  const role = roleName || "-";
  return mode === "users" && names.length ? `${role} · ${designatedText(names)}` : role;
}

export function formatDateTime(value?: string | null): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
