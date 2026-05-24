import type { components, paths } from "../../../../packages/api-client/src/generated/schema";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";
const ADMIN_API_TOKEN = import.meta.env.VITE_ADMIN_API_TOKEN || "local-admin-token";

export type AdminUser = components["schemas"]["CurrentUser"];
export type AdminDashboardSummary = components["schemas"]["AdminDashboardSummary"];
export type AdminUserDetail = components["schemas"]["AdminUserDetail"];
export type ConsultLead = components["schemas"]["ConsultLead"];
export type ConsultLeadDetail = components["schemas"]["ConsultLeadDetail"];
export type RenderAsset = components["schemas"]["RenderAsset"];
export type RenderJob = components["schemas"]["RenderJob"];
export type RenderJobListItem = components["schemas"]["RenderJobListItem"];
export type RenderJobStatus = components["schemas"]["RenderJobStatus"];
export type RenderScene = components["schemas"]["RenderScene"];
export type RenderSceneStatus = components["schemas"]["RenderSceneStatus"];
export type RetryRenderSceneResponse = components["schemas"]["RetryRenderSceneResponse"];
export type StyleTemplate = components["schemas"]["StyleTemplate"];
export type UpdateConsultLeadRequest = components["schemas"]["UpdateConsultLeadRequest"];
export type UpdateStyleTemplateRequest = components["schemas"]["UpdateStyleTemplateRequest"];

type AdminUsersResponse =
  paths["/api/v1/admin/users"]["get"]["responses"][200]["content"]["application/json"];
type AdminDashboardSummaryResponse =
  paths["/api/v1/admin/dashboard/summary"]["get"]["responses"][200]["content"]["application/json"];
type AdminUserDetailResponse =
  paths["/api/v1/admin/users/{user_id}"]["get"]["responses"][200]["content"]["application/json"];
type AdminRenderJobsResponse =
  paths["/api/v1/admin/render-jobs"]["get"]["responses"][200]["content"]["application/json"];
type AdminRenderJobDetailResponse =
  paths["/api/v1/admin/render-jobs/{job_id}"]["get"]["responses"][200]["content"]["application/json"];
type StyleTemplatesResponse =
  paths["/api/v1/style-templates"]["get"]["responses"][200]["content"]["application/json"];
type UpdateStyleTemplateResponse =
  paths["/api/v1/admin/style-templates/{template_id}"]["patch"]["responses"][200]["content"]["application/json"];
type RetryRenderSceneResponseBody =
  paths["/api/v1/admin/render-scenes/{scene_id}/retry"]["post"]["responses"][200]["content"]["application/json"];
type AdminLeadsQuery =
  paths["/api/v1/admin/leads"]["get"]["parameters"]["query"];
type AdminLeadsResponse =
  paths["/api/v1/admin/leads"]["get"]["responses"][200]["content"]["application/json"];
type AdminLeadDetailResponse =
  paths["/api/v1/admin/leads/{lead_id}"]["get"]["responses"][200]["content"]["application/json"];
type UpdateAdminLeadResponse =
  paths["/api/v1/admin/leads/{lead_id}"]["patch"]["responses"][200]["content"]["application/json"];

type HttpMethod = "GET" | "PATCH" | "POST";

interface ApiRequestOptions {
  method: HttpMethod;
  path: string;
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
}

export class ApiClientError extends Error {
  constructor(
    message: string,
    readonly statusCode: number,
  ) {
    super(message);
    this.name = "ApiClientError";
  }
}

function buildUrl(path: string, query?: ApiRequestOptions["query"]): string {
  const url = `${API_BASE_URL}${path}`;

  if (!query) {
    return url;
  }

  const search = Object.entries(query)
    .filter(([, value]) => value !== undefined && value !== null && value !== "")
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
    .join("&");

  return search ? `${url}?${search}` : url;
}

async function parseResponse(response: Response): Promise<unknown> {
  const text = await response.text();

  if (!text) {
    return undefined;
  }

  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

function getValidationMessage(item: unknown): string {
  if (typeof item !== "object" || item === null || !("msg" in item)) {
    return "请求参数不正确";
  }

  const message = (item as { msg?: unknown }).msg;
  return typeof message === "string" ? message : "请求参数不正确";
}

function formatApiError(statusCode: number, data: unknown): string {
  if (statusCode === 501) {
    return "后端接口暂未实现";
  }

  if (typeof data === "object" && data !== null && "detail" in data) {
    const detail = (data as { detail?: unknown }).detail;

    if (typeof detail === "string") {
      return detail;
    }

    if (Array.isArray(detail) && detail.length > 0) {
      return detail.map(getValidationMessage).join("；");
    }
  }

  return `接口请求失败（${statusCode}）`;
}

async function apiRequest<TResponse>(options: ApiRequestOptions): Promise<TResponse> {
  const response = await fetch(buildUrl(options.path, options.query), {
    method: options.method,
    headers: {
      Authorization: `Bearer ${ADMIN_API_TOKEN}`,
      "content-type": "application/json",
    },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await parseResponse(response);

  if (!response.ok) {
    throw new ApiClientError(formatApiError(response.status, data), response.status);
  }

  return data as TResponse;
}

export function getErrorMessage(error: unknown, fallback = "操作失败"): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

export function listAdminUsers(): Promise<AdminUsersResponse> {
  return apiRequest<AdminUsersResponse>({
    method: "GET",
    path: "/api/v1/admin/users",
  });
}

export function getAdminDashboardSummary(): Promise<AdminDashboardSummaryResponse> {
  return apiRequest<AdminDashboardSummaryResponse>({
    method: "GET",
    path: "/api/v1/admin/dashboard/summary",
  });
}

export function getAdminUser(userId: string): Promise<AdminUserDetailResponse> {
  return apiRequest<AdminUserDetailResponse>({
    method: "GET",
    path: `/api/v1/admin/users/${encodeURIComponent(userId)}`,
  });
}

export function listAdminRenderJobs(): Promise<AdminRenderJobsResponse> {
  return apiRequest<AdminRenderJobsResponse>({
    method: "GET",
    path: "/api/v1/admin/render-jobs",
  });
}

export function getAdminRenderJob(jobId: string): Promise<AdminRenderJobDetailResponse> {
  return apiRequest<AdminRenderJobDetailResponse>({
    method: "GET",
    path: `/api/v1/admin/render-jobs/${encodeURIComponent(jobId)}`,
  });
}

export function retryRenderScene(sceneId: string): Promise<RetryRenderSceneResponseBody> {
  return apiRequest<RetryRenderSceneResponseBody>({
    method: "POST",
    path: `/api/v1/admin/render-scenes/${sceneId}/retry`,
  });
}

export function listStyleTemplates(): Promise<StyleTemplatesResponse> {
  return apiRequest<StyleTemplatesResponse>({
    method: "GET",
    path: "/api/v1/style-templates",
  });
}

export function updateStyleTemplate(
  templateId: string,
  body: UpdateStyleTemplateRequest,
): Promise<UpdateStyleTemplateResponse> {
  return apiRequest<UpdateStyleTemplateResponse>({
    body,
    method: "PATCH",
    path: `/api/v1/admin/style-templates/${templateId}`,
  });
}

export function listAdminLeads(query: AdminLeadsQuery = {}): Promise<AdminLeadsResponse> {
  return apiRequest<AdminLeadsResponse>({
    method: "GET",
    path: "/api/v1/admin/leads",
    query,
  });
}

export function getAdminLead(leadId: string): Promise<AdminLeadDetailResponse> {
  return apiRequest<AdminLeadDetailResponse>({
    method: "GET",
    path: `/api/v1/admin/leads/${encodeURIComponent(leadId)}`,
  });
}

export function updateAdminLead(
  leadId: string,
  body: UpdateConsultLeadRequest,
): Promise<UpdateAdminLeadResponse> {
  return apiRequest<UpdateAdminLeadResponse>({
    body,
    method: "PATCH",
    path: `/api/v1/admin/leads/${encodeURIComponent(leadId)}`,
  });
}
