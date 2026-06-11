const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";
const AUTH_STORAGE_KEYS = {
  accessToken: "wangjia-access-token",
  refreshToken: "wangjia-refresh-token",
};

export class ApiClientError extends Error {
  constructor(
    message: string,
    readonly statusCode: number,
  ) {
    super(message);
    this.name = "ApiClientError";
  }
}

function getStoredToken(key: string): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(key);
}

function setStoredToken(key: string, value: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(key, value);
}

function removeStoredToken(key: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(key);
}

export function getAccessToken(): string | null {
  return getStoredToken(AUTH_STORAGE_KEYS.accessToken);
}

export function getRefreshToken(): string | null {
  return getStoredToken(AUTH_STORAGE_KEYS.refreshToken);
}

export function setTokens(accessToken: string, refreshToken: string): void {
  setStoredToken(AUTH_STORAGE_KEYS.accessToken, accessToken);
  setStoredToken(AUTH_STORAGE_KEYS.refreshToken, refreshToken);
}

export function clearTokens(): void {
  removeStoredToken(AUTH_STORAGE_KEYS.accessToken);
  removeStoredToken(AUTH_STORAGE_KEYS.refreshToken);
}

export function hasAuthCredential(): boolean {
  return Boolean(getAccessToken());
}

function buildUrl(path: string, query?: Record<string, string | undefined>): string {
  const url = `${API_BASE_URL}${path}`;
  if (!query) return url;
  const search = Object.entries(query)
    .filter(([, v]) => v !== undefined)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v!)}`)
    .join("&");
  return search ? `${url}?${search}` : url;
}

async function parseResponse(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return undefined;
  try { return JSON.parse(text) as unknown; } catch { return text; }
}

function formatApiError(statusCode: number, data: unknown): string {
  if (typeof data === "object" && data !== null && "detail" in data) {
    const d = (data as { detail?: unknown }).detail;
    if (typeof d === "string") return d;
    if (typeof d === "object" && d !== null && "message" in d) {
      return String((d as { message: unknown }).message ?? `接口请求失败（${statusCode}）`);
    }
  }
  if (statusCode === 501) return "后端接口暂未实现";
  return `接口请求失败（${statusCode}）`;
}

type HttpMethod = "GET" | "POST" | "PATCH" | "PUT" | "DELETE";

interface ApiRequestOptions {
  method: HttpMethod;
  path: string;
  body?: unknown;
  includeAuth?: boolean;
  query?: Record<string, string | undefined>;
}

export function getErrorMessage(error: unknown, fallback = "操作失败"): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

let onUnauthorized: (() => void) | null = null;

export function setOnUnauthorized(handler: () => void): void {
  onUnauthorized = handler;
}

export async function apiRequest<TResponse>(options: ApiRequestOptions): Promise<TResponse> {
  const shouldIncludeAuth = options.includeAuth !== false;
  const token = shouldIncludeAuth ? getAccessToken() : null;
  const headers: HeadersInit = { "content-type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(buildUrl(options.path, options.query), {
    method: options.method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await parseResponse(response);

  if (!response.ok) {
    if (response.status === 401 && shouldIncludeAuth && token && onUnauthorized) {
      onUnauthorized();
    }
    throw new ApiClientError(formatApiError(response.status, data), response.status);
  }

  return data as TResponse;
}

// ---------------------------------------------------------------------------
// Auth API
// ---------------------------------------------------------------------------
export interface LoginRequest {
  username: string;
  password: string;
  client_id: string;
  tenant_id?: string | null;
}

export interface TokenSubject {
  identity_user_id: string;
  tenant_id: string | null;
  membership_id: string | null;
  subject_scope: string;
  client_id: string;
  roles: string[];
  permissions: string[];
}

export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  subject: TokenSubject;
}

export function authLogin(body: LoginRequest): Promise<LoginResponse> {
  return apiRequest<LoginResponse>({
    body,
    includeAuth: false,
    method: "POST",
    path: "/api/v1/auth/login",
  });
}

export function authRefresh(refreshToken: string): Promise<LoginResponse> {
  return apiRequest<LoginResponse>({
    body: { refresh_token: refreshToken },
    includeAuth: false,
    method: "POST",
    path: "/api/v1/auth/refresh",
  });
}

export function authLogout(): Promise<void> {
  return apiRequest<void>({ method: "POST", path: "/api/v1/auth/logout" });
}

export function authSelectTenant(tenantId: string): Promise<LoginResponse> {
  return apiRequest<LoginResponse>({
    body: { tenant_id: tenantId },
    method: "POST",
    path: "/api/v1/auth/select-tenant",
  });
}

export interface SwitchEntryRequest {
  target_client_id: string;
  target_tenant_id?: string | null;
}

export function authSwitchEntry(body: SwitchEntryRequest): Promise<LoginResponse> {
  return apiRequest<LoginResponse>({ body, method: "POST", path: "/api/v1/auth/switch-entry" });
}

// ---------------------------------------------------------------------------
// Identity API
// ---------------------------------------------------------------------------
export interface TenantInfo {
  id: string;
  name: string;
  code: string;
}

export interface MembershipInfo {
  id: string;
  joined_at: string;
}

export interface MeResponse {
  identity_user_id: string;
  username: string | null;
  display_name: string | null;
  subject_scope: string;
  tenant: TenantInfo | null;
  membership: MembershipInfo | null;
  client_id: string;
  client_type: string;
  roles: string[];
  permissions: string[];
  modules_enabled: string[];
  session_id: string;
  session_expires_at: string;
}

export function getIdentityMe(): Promise<MeResponse> {
  return apiRequest<MeResponse>({ method: "GET", path: "/api/v1/identity/me" });
}

export interface SessionItem {
  id: string;
  client_id: string;
  client_type: string;
  device_label: string | null;
  user_agent: string | null;
  ip_address: string | null;
  issued_at: string;
  last_seen_at: string;
  expires_at: string;
  is_current: boolean;
  revoked_at: string | null;
}

export interface SessionsResponse {
  sessions: SessionItem[];
}

export function listMySessions(): Promise<SessionsResponse> {
  return apiRequest<SessionsResponse>({ method: "GET", path: "/api/v1/identity/me/sessions" });
}

export function revokeMySession(sessionId: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/identity/me/sessions/${encodeURIComponent(sessionId)}`,
  });
}

export interface ModuleAccessItem {
  module_code: string;
  enabled: boolean;
  enabled_at: string | null;
  disabled_at: string | null;
}

export interface ModuleAccessListResponse {
  modules: ModuleAccessItem[];
}

export function getTenantModules(tenantId: string): Promise<ModuleAccessListResponse> {
  return apiRequest<ModuleAccessListResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/modules`,
  });
}

export function setTenantModule(
  tenantId: string, moduleCode: string, enabled: boolean,
): Promise<ModuleAccessItem> {
  return apiRequest<ModuleAccessItem>({
    body: { enabled },
    method: "PUT",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/modules/${encodeURIComponent(moduleCode)}`,
  });
}

export interface RoleItem {
  id: string;
  code: string;
  scope: string;
  name: string;
  is_system: boolean;
  tenant_id: string | null;
  description: string | null;
  permissions: string[];
}

export interface RoleListResponse {
  roles: RoleItem[];
}

export function listTenantRoles(tenantId: string): Promise<RoleListResponse> {
  return apiRequest<RoleListResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/roles`,
  });
}

export interface CreateRoleRequest {
  code: string;
  name: string;
  description?: string | null;
  permissions: string[];
}

export function createTenantRole(
  tenantId: string, body: CreateRoleRequest,
): Promise<RoleListResponse> {
  return apiRequest<RoleListResponse>({
    body, method: "POST",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/roles`,
  });
}

export function updateTenantRole(
  tenantId: string, roleId: string, body: { name?: string; description?: string; permissions?: string[] },
): Promise<RoleListResponse> {
  return apiRequest<RoleListResponse>({
    body, method: "PATCH",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/roles/${encodeURIComponent(roleId)}`,
  });
}

export function deleteTenantRole(tenantId: string, roleId: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/roles/${encodeURIComponent(roleId)}`,
  });
}

export interface MemberInfo {
  membership_id: string;
  identity_user_id: string;
  display_name: string | null;
  email: string;
  status: string;
  roles: string[];
  joined_at: string;
}

export interface MembershipsResponse {
  members: MemberInfo[];
}

export function listTenantMembers(tenantId: string): Promise<MembershipsResponse> {
  return apiRequest<MembershipsResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships`,
  });
}

export function setMemberRoles(
  tenantId: string, memberId: string, roleIds: string[],
): Promise<MemberInfo> {
  return apiRequest<MemberInfo>({
    body: { role_ids: roleIds },
    method: "PUT",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships/${encodeURIComponent(memberId)}/roles`,
  });
}

export function listTenantMemberSessions(
  tenantId: string, memberId: string,
): Promise<SessionsResponse> {
  return apiRequest<SessionsResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/sessions`,
    query: { member_id: memberId },
  });
}

export function revokeTenantMemberSession(
  tenantId: string, sessionId: string,
): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/sessions/${encodeURIComponent(sessionId)}`,
  });
}

// ---------------------------------------------------------------------------
// Style Templates API
// ---------------------------------------------------------------------------
export interface StyleTemplate {
  id: string;
  code: string;
  name: string;
  description: string;
  enabled: boolean;
  prompt_config: Record<string, unknown>;
}

export function listStyleTemplates(): Promise<StyleTemplate[]> {
  return apiRequest<StyleTemplate[]>({ method: "GET", path: "/api/v1/style-templates" });
}

export interface UpdateStyleTemplateRequest {
  name?: string;
  description?: string;
  enabled?: boolean;
  prompt_config?: Record<string, unknown>;
}

export function updateStyleTemplate(
  templateId: string, body: UpdateStyleTemplateRequest,
): Promise<StyleTemplate> {
  return apiRequest<StyleTemplate>({
    body, method: "PATCH",
    path: `/api/v1/style-templates/${encodeURIComponent(templateId)}`,
  });
}

// ---------------------------------------------------------------------------
// Admin: Leads
// ---------------------------------------------------------------------------
export interface ConsultLead {
  id: string;
  phone: string;
  contact_name: string | null;
  style_template_id: string | null;
  city: string | null;
  status: string;
  created_at: string;
}

export function listAdminLeads(): Promise<ConsultLead[]> {
  return apiRequest<ConsultLead[]>({ method: "GET", path: "/api/v1/admin/leads" });
}

// ---------------------------------------------------------------------------
// Render Jobs
// ---------------------------------------------------------------------------
export type RenderJobStatus =
  | "CREATED"
  | "PLAN_RESOLVED"
  | "STRUCTURE_READY"
  | "QUEUED"
  | "RENDERING"
  | "PARTIAL_READY"
  | "SUCCEEDED"
  | "FAILED"
  | "EXPIRED";

export interface RenderJob {
  id: string;
  user_id: string;
  status: RenderJobStatus;
  floor_plan_snapshot?: Record<string, unknown> | null;
  structure_snapshot?: Record<string, unknown> | null;
  style_template?: StyleTemplate | null;
  scenes?: RenderScene[];
  completed_scene_count: number;
  failed_scene_count: number;
  failure_summary?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface RenderJobListItem {
  id: string;
  status: RenderJobStatus;
  floor_plan_snapshot?: Record<string, unknown> | null;
  style_template?: StyleTemplate | null;
  completed_scene_count: number;
  failed_scene_count: number;
  failure_summary?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export type RenderSceneStatus = "PENDING" | "RENDERING" | "SUCCEEDED" | "FAILED";

export interface RenderAsset {
  id: string;
  scene_id: string;
  image_url: string;
  width: number;
  height: number;
  provider_request_id?: string | null;
}

export interface RenderScene {
  id: string;
  job_id: string;
  room_type: string;
  status: RenderSceneStatus;
  assets: RenderAsset[];
  failure_reason?: string | null;
}

// ---------------------------------------------------------------------------
// Admin Render Job API
// ---------------------------------------------------------------------------
export function listAdminRenderJobs(): Promise<RenderJob[]> {
  return apiRequest<RenderJob[]>({ method: "GET", path: "/api/v1/admin/render-jobs" });
}

export function getAdminRenderJob(jobId: string): Promise<RenderJob> {
  return apiRequest<RenderJob>({
    method: "GET",
    path: `/api/v1/admin/render-jobs/${encodeURIComponent(jobId)}`,
  });
}

// ---------------------------------------------------------------------------
// Admin Dashboard
// ---------------------------------------------------------------------------
export interface AdminDashboardSummary {
  task_counts: Record<string, number>;
  lead_counts: Record<string, number>;
  recent_render_jobs: RenderJobListItem[];
  recent_leads: ConsultLead[];
}

export function getAdminDashboardSummary(): Promise<AdminDashboardSummary> {
  return apiRequest<AdminDashboardSummary>({ method: "GET", path: "/api/v1/admin/dashboard" });
}

// ---------------------------------------------------------------------------
// Admin Users API
// ---------------------------------------------------------------------------
export interface AdminUser {
  id: string;
  openid: string | null;
  phone: string | null;
  display_name: string | null;
  status: string;
  created_at: string;
}

export function listAdminUsers(): Promise<AdminUser[]> {
  return apiRequest<AdminUser[]>({ method: "GET", path: "/api/v1/admin/users" });
}

// ---------------------------------------------------------------------------
// Admin Quota Config API
// ---------------------------------------------------------------------------
export interface AdminQuotaConfig {
  daily_free_quota: number;
}

export function getAdminQuotaConfig(): Promise<AdminQuotaConfig> {
  return apiRequest<AdminQuotaConfig>({ method: "GET", path: "/api/v1/admin/config/quota" });
}

export function updateAdminQuotaConfig(body: { daily_free_quota: number }): Promise<AdminQuotaConfig> {
  return apiRequest<AdminQuotaConfig>({ body, method: "PUT", path: "/api/v1/admin/config/quota" });
}

// ---------------------------------------------------------------------------
// Admin AI Provider Config API
// ---------------------------------------------------------------------------
export interface AdminAiProviderConfig {
  ai_renderer_mode: string;
  api_key_configured: boolean;
  openai_base_url: string;
  openai_image_model: string;
  openai_image_size: string;
  openai_image_quality: string;
  openai_image_output_format: string;
  openai_request_timeout_seconds: number;
}

export interface UpdateAdminAiProviderConfigRequest {
  ai_renderer_mode?: string;
  api_key?: string;
  openai_base_url?: string;
  openai_image_model?: string;
  openai_image_size?: string;
  openai_image_quality?: string;
  openai_image_output_format?: string;
  openai_request_timeout_seconds?: number;
}

export interface ProviderConnectionTestResult {
  success: boolean;
  message: string;
}

export function getAdminAiProviderConfig(): Promise<AdminAiProviderConfig> {
  return apiRequest<AdminAiProviderConfig>({ method: "GET", path: "/api/v1/admin/config/ai-provider" });
}

export function updateAdminAiProviderConfig(body: UpdateAdminAiProviderConfigRequest): Promise<AdminAiProviderConfig> {
  return apiRequest<AdminAiProviderConfig>({ body, method: "PUT", path: "/api/v1/admin/config/ai-provider" });
}

export function testAdminAiProviderConfig(): Promise<ProviderConnectionTestResult> {
  return apiRequest<ProviderConnectionTestResult>({ method: "POST", path: "/api/v1/admin/config/ai-provider/test" });
}

// ---------------------------------------------------------------------------
// Admin Rendering Config API
// ---------------------------------------------------------------------------
export interface AdminRenderingConfig {
  ai_renderer_mode: string;
  render_job_expire_after_minutes: number;
  render_job_expiry_check_interval_seconds: number;
  render_job_queue_backend: string;
}

export function getAdminRenderingConfig(): Promise<AdminRenderingConfig> {
  return apiRequest<AdminRenderingConfig>({ method: "GET", path: "/api/v1/admin/config/rendering" });
}

export function updateAdminRenderingConfig(body: {
  render_job_expire_after_minutes: number;
  render_job_expiry_check_interval_seconds: number;
}): Promise<AdminRenderingConfig> {
  return apiRequest<AdminRenderingConfig>({ body, method: "PUT", path: "/api/v1/admin/config/rendering" });
}

// ---------------------------------------------------------------------------
// Admin Feature Flags Config API
// ---------------------------------------------------------------------------
export interface AdminFeatureFlagsConfig {
  consult_lead_enabled: boolean;
  render_retry_enabled: boolean;
  wechat_subscribe_message_enabled: boolean;
}

export function getAdminFeatureFlagsConfig(): Promise<AdminFeatureFlagsConfig> {
  return apiRequest<AdminFeatureFlagsConfig>({ method: "GET", path: "/api/v1/admin/config/feature-flags" });
}

export function updateAdminFeatureFlagsConfig(body: AdminFeatureFlagsConfig): Promise<AdminFeatureFlagsConfig> {
  return apiRequest<AdminFeatureFlagsConfig>({ body, method: "PUT", path: "/api/v1/admin/config/feature-flags" });
}

// ---------------------------------------------------------------------------
// Admin Kujiale Config API
// ---------------------------------------------------------------------------
export interface AdminKujialeConfig {
  kujiale_mode: string;
  app_key_configured: boolean;
  app_secret_configured: boolean;
}

export interface UpdateAdminKujialeConfigRequest {
  kujiale_mode?: string;
  app_key?: string;
  app_secret?: string;
}

export function getAdminKujialeConfig(): Promise<AdminKujialeConfig> {
  return apiRequest<AdminKujialeConfig>({ method: "GET", path: "/api/v1/admin/config/kujiale" });
}

export function updateAdminKujialeConfig(body: UpdateAdminKujialeConfigRequest): Promise<AdminKujialeConfig> {
  return apiRequest<AdminKujialeConfig>({ body, method: "PUT", path: "/api/v1/admin/config/kujiale" });
}

export function testAdminKujialeConfig(): Promise<ProviderConnectionTestResult> {
  return apiRequest<ProviderConnectionTestResult>({ method: "POST", path: "/api/v1/admin/config/kujiale/test" });
}
