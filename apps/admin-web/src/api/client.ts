import type { components, paths } from "../../../../packages/api-client/src/generated/schema";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";
const ADMIN_SESSION_STORAGE_KEY = "wangjia-admin-session-token";
const ADMIN_API_TOKEN = import.meta.env.VITE_ADMIN_API_TOKEN || "";

export type AdminUser = components["schemas"]["CurrentUser"];
export type CurrentAdmin = components["schemas"]["CurrentAdmin"];
export type AdminAiProviderConfig = components["schemas"]["AdminAiProviderConfig"];
export type AdminDashboardSummary = components["schemas"]["AdminDashboardSummary"];
export type AdminLoginRequest = components["schemas"]["AdminLoginRequest"];
export type AdminLoginResponse = components["schemas"]["AdminLoginResponse"];
export type AdminFeatureFlagsConfig = components["schemas"]["AdminFeatureFlagsConfig"];
export type AdminKujialeConfig = components["schemas"]["AdminKujialeConfig"];
export type AdminQuotaConfig = components["schemas"]["AdminQuotaConfig"];
export type AdminRenderingConfig = components["schemas"]["AdminRenderingConfig"];
export type ProviderConnectionTestResult = components["schemas"]["ProviderConnectionTestResult"];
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
export type UpdateAdminFeatureFlagsConfigRequest =
  components["schemas"]["UpdateAdminFeatureFlagsConfigRequest"];
export type UpdateAdminAiProviderConfigRequest =
  components["schemas"]["UpdateAdminAiProviderConfigRequest"];
export type UpdateAdminKujialeConfigRequest =
  components["schemas"]["UpdateAdminKujialeConfigRequest"];
export type UpdateAdminQuotaConfigRequest =
  components["schemas"]["UpdateAdminQuotaConfigRequest"];
export type UpdateAdminRenderingConfigRequest =
  components["schemas"]["UpdateAdminRenderingConfigRequest"];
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
type AdminLoginResponseBody =
  paths["/api/v1/admin/auth/login"]["post"]["responses"][200]["content"]["application/json"];
type CurrentAdminResponse =
  paths["/api/v1/admin/auth/me"]["get"]["responses"][200]["content"]["application/json"];
type AdminQuotaConfigResponse =
  paths["/api/v1/admin/config/quota"]["get"]["responses"][200]["content"]["application/json"];
type UpdateAdminQuotaConfigResponse =
  paths["/api/v1/admin/config/quota"]["patch"]["responses"][200]["content"]["application/json"];
type AdminRenderingConfigResponse =
  paths["/api/v1/admin/config/rendering"]["get"]["responses"][200]["content"]["application/json"];
type UpdateAdminRenderingConfigResponse =
  paths["/api/v1/admin/config/rendering"]["patch"]["responses"][200]["content"]["application/json"];
type AdminFeatureFlagsConfigResponse =
  paths["/api/v1/admin/config/feature-flags"]["get"]["responses"][200]["content"]["application/json"];
type UpdateAdminFeatureFlagsConfigResponse =
  paths["/api/v1/admin/config/feature-flags"]["patch"]["responses"][200]["content"]["application/json"];
type AdminAiProviderConfigResponse =
  paths["/api/v1/admin/config/ai-providers"]["get"]["responses"][200]["content"]["application/json"];
type UpdateAdminAiProviderConfigResponse =
  paths["/api/v1/admin/config/ai-providers"]["patch"]["responses"][200]["content"]["application/json"];
type TestAdminAiProviderConfigResponse =
  paths["/api/v1/admin/config/ai-providers/test"]["post"]["responses"][200]["content"]["application/json"];
type AdminKujialeConfigResponse =
  paths["/api/v1/admin/config/kujiale"]["get"]["responses"][200]["content"]["application/json"];
type UpdateAdminKujialeConfigResponse =
  paths["/api/v1/admin/config/kujiale"]["patch"]["responses"][200]["content"]["application/json"];
type TestAdminKujialeConfigResponse =
  paths["/api/v1/admin/config/kujiale/test"]["post"]["responses"][200]["content"]["application/json"];

type HttpMethod = "GET" | "PATCH" | "POST";

interface ApiRequestOptions {
  method: HttpMethod;
  path: string;
  body?: unknown;
  includeAuth?: boolean;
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

function getStoredAdminSessionToken(): string {
  if (typeof window === "undefined") {
    return "";
  }

  return window.localStorage.getItem(ADMIN_SESSION_STORAGE_KEY) ?? "";
}

function getAdminCredential(): string {
  return getStoredAdminSessionToken() || ADMIN_API_TOKEN;
}

function redirectToLoginAfterUnauthorized(): void {
  if (typeof window === "undefined") {
    return;
  }

  const currentPath = `${window.location.pathname}${window.location.search}`;
  const loginPath = currentPath.startsWith("/login")
    ? "/login"
    : `/login?redirect=${encodeURIComponent(currentPath)}`;
  window.location.assign(loginPath);
}

export function setAdminSessionToken(token: string): void {
  if (typeof window === "undefined") {
    return;
  }

  window.localStorage.setItem(ADMIN_SESSION_STORAGE_KEY, token);
}

export function clearAdminSessionToken(): void {
  if (typeof window === "undefined") {
    return;
  }

  window.localStorage.removeItem(ADMIN_SESSION_STORAGE_KEY);
}

export function hasAdminCredential(): boolean {
  return Boolean(getAdminCredential());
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
  const shouldIncludeAuth = options.includeAuth !== false;
  const storedSessionToken = getStoredAdminSessionToken();
  const credential = shouldIncludeAuth ? storedSessionToken || ADMIN_API_TOKEN : "";
  const headers: HeadersInit = {
    "content-type": "application/json",
  };

  if (credential) {
    headers.Authorization = `Bearer ${credential}`;
  }

  const response = await fetch(buildUrl(options.path, options.query), {
    method: options.method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await parseResponse(response);

  if (!response.ok) {
    if (response.status === 401 && shouldIncludeAuth && storedSessionToken) {
      clearAdminSessionToken();
      redirectToLoginAfterUnauthorized();
    }

    throw new ApiClientError(formatApiError(response.status, data), response.status);
  }

  return data as TResponse;
}

export function getErrorMessage(error: unknown, fallback = "操作失败"): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

export function adminLogin(body: AdminLoginRequest): Promise<AdminLoginResponseBody> {
  return apiRequest<AdminLoginResponseBody>({
    body,
    includeAuth: false,
    method: "POST",
    path: "/api/v1/admin/auth/login",
  });
}

export function getCurrentAdmin(): Promise<CurrentAdminResponse> {
  return apiRequest<CurrentAdminResponse>({
    method: "GET",
    path: "/api/v1/admin/auth/me",
  });
}

export function getAdminQuotaConfig(): Promise<AdminQuotaConfigResponse> {
  return apiRequest<AdminQuotaConfigResponse>({
    method: "GET",
    path: "/api/v1/admin/config/quota",
  });
}

export function updateAdminQuotaConfig(
  body: UpdateAdminQuotaConfigRequest,
): Promise<UpdateAdminQuotaConfigResponse> {
  return apiRequest<UpdateAdminQuotaConfigResponse>({
    body,
    method: "PATCH",
    path: "/api/v1/admin/config/quota",
  });
}

export function getAdminRenderingConfig(): Promise<AdminRenderingConfigResponse> {
  return apiRequest<AdminRenderingConfigResponse>({
    method: "GET",
    path: "/api/v1/admin/config/rendering",
  });
}

export function updateAdminRenderingConfig(
  body: UpdateAdminRenderingConfigRequest,
): Promise<UpdateAdminRenderingConfigResponse> {
  return apiRequest<UpdateAdminRenderingConfigResponse>({
    body,
    method: "PATCH",
    path: "/api/v1/admin/config/rendering",
  });
}

export function getAdminFeatureFlagsConfig(): Promise<AdminFeatureFlagsConfigResponse> {
  return apiRequest<AdminFeatureFlagsConfigResponse>({
    method: "GET",
    path: "/api/v1/admin/config/feature-flags",
  });
}

export function updateAdminFeatureFlagsConfig(
  body: UpdateAdminFeatureFlagsConfigRequest,
): Promise<UpdateAdminFeatureFlagsConfigResponse> {
  return apiRequest<UpdateAdminFeatureFlagsConfigResponse>({
    body,
    method: "PATCH",
    path: "/api/v1/admin/config/feature-flags",
  });
}

export function getAdminAiProviderConfig(): Promise<AdminAiProviderConfigResponse> {
  return apiRequest<AdminAiProviderConfigResponse>({
    method: "GET",
    path: "/api/v1/admin/config/ai-providers",
  });
}

export function updateAdminAiProviderConfig(
  body: UpdateAdminAiProviderConfigRequest,
): Promise<UpdateAdminAiProviderConfigResponse> {
  return apiRequest<UpdateAdminAiProviderConfigResponse>({
    body,
    method: "PATCH",
    path: "/api/v1/admin/config/ai-providers",
  });
}

export function testAdminAiProviderConfig(): Promise<TestAdminAiProviderConfigResponse> {
  return apiRequest<TestAdminAiProviderConfigResponse>({
    method: "POST",
    path: "/api/v1/admin/config/ai-providers/test",
  });
}

export function getAdminKujialeConfig(): Promise<AdminKujialeConfigResponse> {
  return apiRequest<AdminKujialeConfigResponse>({
    method: "GET",
    path: "/api/v1/admin/config/kujiale",
  });
}

export function updateAdminKujialeConfig(
  body: UpdateAdminKujialeConfigRequest,
): Promise<UpdateAdminKujialeConfigResponse> {
  return apiRequest<UpdateAdminKujialeConfigResponse>({
    body,
    method: "PATCH",
    path: "/api/v1/admin/config/kujiale",
  });
}

export function testAdminKujialeConfig(): Promise<TestAdminKujialeConfigResponse> {
  return apiRequest<TestAdminKujialeConfigResponse>({
    method: "POST",
    path: "/api/v1/admin/config/kujiale/test",
  });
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
