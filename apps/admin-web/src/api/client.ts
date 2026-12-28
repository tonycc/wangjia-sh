import type { components } from "../../../../packages/api-client/src/generated/schema";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";
const AUTH_STORAGE_KEYS = {
  accessToken: "wangjia-access-token",
  refreshToken: "wangjia-refresh-token",
};

export class ApiClientError extends Error {
  /** 后端结构化错误码（`detail.code`），无则为 undefined */
  readonly code: string | undefined;
  /** 后端原始 `detail` 对象，供页面展示附加明细（如提审失败的产品列表） */
  readonly detail: Record<string, unknown> | undefined;

  constructor(
    message: string,
    readonly statusCode: number,
    data?: unknown,
  ) {
    super(message);
    this.name = "ApiClientError";
    const detail = typeof data === "object" && data !== null && "detail" in data
      ? (data as { detail?: unknown }).detail
      : undefined;
    this.detail = typeof detail === "object" && detail !== null && !Array.isArray(detail)
      ? detail as Record<string, unknown>
      : undefined;
    this.code = typeof this.detail?.code === "string" ? this.detail.code : undefined;
  }
}

export function getErrorCode(error: unknown): string | undefined {
  return error instanceof ApiClientError ? error.code : undefined;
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
  return getAccessToken() !== null;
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
    if (typeof d === "object" && d !== null && "available_tenants" in d) {
      return `TENANT_SELECTION_REQUIRED ${JSON.stringify(d)}`;
    }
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
  retry?: boolean;
  headers?: Record<string, string>;
}

export function getErrorMessage(error: unknown, fallback = "操作失败"): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

let onUnauthorized: (() => void) | null = null;
let onTokensRefreshed: ((response: LoginResponse) => void) | null = null;
let tokenRefreshPromise: Promise<LoginResponse | null> | null = null;
/** 最近一次刷新前后的令牌，用来区分“令牌已刷新”和“换了登录”。 */
let lastRefresh: { from: string | null; to: string } | null = null;

export function setOnUnauthorized(handler: () => void): void {
  onUnauthorized = handler;
}

export function setOnTokensRefreshed(handler: (response: LoginResponse) => void): void {
  onTokensRefreshed = handler;
}

async function refreshAccessToken(): Promise<LoginResponse | null> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return null;
  if (!tokenRefreshPromise) {
    tokenRefreshPromise = authRefresh(refreshToken)
      .then((response) => {
        // A login/logout may have replaced the session while refresh was in flight.
        if (getRefreshToken() !== refreshToken) return null;
        lastRefresh = { from: getAccessToken(), to: response.access_token };
        setTokens(response.access_token, response.refresh_token);
        onTokensRefreshed?.(response);
        return response;
      })
      .catch(() => null)
      .finally(() => {
        tokenRefreshPromise = null;
      });
  }
  return tokenRefreshPromise;
}

interface AuthenticatedFetchInit {
  method: HttpMethod;
  headers: Record<string, string>;
  body?: BodyInit;
}

async function fetchWithAuth(
  url: string,
  init: AuthenticatedFetchInit,
  authenticate: boolean,
  retry: boolean,
): Promise<Response> {
  const token = authenticate ? getAccessToken() : null;
  const headers = { ...init.headers };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(url, { ...init, headers });
  if (response.status !== 401 || !authenticate || !token) return response;
  if (token !== getAccessToken()) {
    // 其他并发请求已刷新令牌时用新令牌重试；退出或换了登录则不重试。
    const refreshed = lastRefresh?.from === token && lastRefresh.to === getAccessToken();
    return refreshed && !retry ? fetchWithAuth(url, init, authenticate, true) : response;
  }
  if (!retry) {
    const refreshed = await refreshAccessToken();
    if (refreshed && token !== getAccessToken()) {
      return fetchWithAuth(url, init, authenticate, true);
    }
  }
  if (token === getAccessToken()) onUnauthorized?.();
  return response;
}

export async function apiRequest<TResponse>(options: ApiRequestOptions): Promise<TResponse> {
  const shouldIncludeAuth = options.includeAuth !== false;
  const headers: Record<string, string> = {
    "content-type": "application/json",
    ...(options.headers ?? {}),
  };

  const response = await fetchWithAuth(buildUrl(options.path, options.query), {
    method: options.method,
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  }, shouldIncludeAuth, Boolean(options.retry));
  const data = await parseResponse(response);

  if (!response.ok) {
    throw new ApiClientError(formatApiError(response.status, data), response.status, data);
  }

  return data as TResponse;
}

interface ApiUploadOptions {
  method: HttpMethod;
  path: string;
  body: FormData;
  query?: Record<string, string | undefined>;
}

// multipart 上传:不设置 content-type,由浏览器生成 boundary
export async function apiUpload<TResponse>(options: ApiUploadOptions): Promise<TResponse> {
  const response = await fetchWithAuth(buildUrl(options.path, options.query), {
    method: options.method,
    headers: {},
    body: options.body,
  }, true, false);
  const data = await parseResponse(response);

  if (!response.ok) {
    throw new ApiClientError(formatApiError(response.status, data), response.status, data);
  }

  return data as TResponse;
}

export async function apiDownload(path: string): Promise<Blob> {
  const response = await fetchWithAuth(buildUrl(path), {
    method: "GET",
    headers: {},
  }, true, false);

  if (!response.ok) {
    const data = await parseResponse(response);
    throw new ApiClientError(formatApiError(response.status, data), response.status, data);
  }

  return response.blob();
}

function parseContentDispositionFilename(header: string | null): string | null {
  if (!header) return null;
  const utf8Match = header.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim());
    } catch {
      return utf8Match[1].trim();
    }
  }
  const plainMatch = header.match(/filename="?([^";]+)"?/i);
  return plainMatch?.[1]?.trim() || null;
}

export async function apiPostDownload(
  path: string,
  body: unknown,
): Promise<{ blob: Blob; filename: string | null }> {
  const response = await fetchWithAuth(buildUrl(path), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }, true, false);

  if (!response.ok) {
    const data = await parseResponse(response);
    throw new ApiClientError(formatApiError(response.status, data), response.status, data);
  }

  return {
    blob: await response.blob(),
    filename: parseContentDispositionFilename(response.headers.get("content-disposition")),
  };
}

// ---------------------------------------------------------------------------
// Auth API
// ---------------------------------------------------------------------------
export interface LoginRequest {
  account: string;
  password: string;
  client_id: string;
  tenant_id?: string | null;
  entry_role?: "tenant-admin" | "project-ops" | "brand-party";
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
  email: string | null;
  phone: string | null;
  display_name: string | null;
  subject_scope: string;
  tenant: TenantInfo | null;
  membership: MembershipInfo | null;
  organization_name?: string | null;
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

export interface PermissionInfo {
  code: string;
  scope: string;
  category: string;
  category_name: string;
  category_order: number;
  description: string | null;
}

export interface PermissionListResponse {
  permissions: PermissionInfo[];
}

export interface PermissionCatalogItem {
  code: string;
  scope: string;
  category: string;
  category_name: string;
  category_order: number;
  description: string | null;
  status: "active" | "inactive";
  assignable: boolean;
  system_roles: string[];
  custom_role_count: number;
}

export interface PermissionCatalogResponse {
  permissions: PermissionCatalogItem[];
}

export function listTenantRoles(tenantId: string): Promise<RoleListResponse> {
  return apiRequest<RoleListResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/roles`,
  });
}

export function listTenantPermissions(tenantId: string): Promise<PermissionListResponse> {
  return apiRequest<PermissionListResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/permissions`,
  });
}

export function listPermissionCatalog(): Promise<PermissionCatalogResponse> {
  return apiRequest<PermissionCatalogResponse>({
    method: "GET",
    path: "/api/v1/identity/permissions",
  });
}

export interface CreateRoleRequest {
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
  tenantId: string,
  roleId: string,
  body: { name?: string; description?: string | null; permissions?: string[] },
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
  email: string | null;
  phone: string | null;
  status: string;
  identity_status?: string | null;
  roles: string[];
  headquarters?: boolean;
  organization_id?: string | null;
  organization_name?: string | null;
  joined_at: string;
  last_login_at: string | null;
  mfa_enabled: boolean;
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

export interface CreateTenantUserInput {
  email?: string | null;
  phone?: string | null;
  display_name?: string | null;
  password: string;
  role_ids: string[];
  headquarters?: boolean;
  organization_id?: string | null;
}

export function createTenantUser(
  tenantId: string,
  body: CreateTenantUserInput,
): Promise<MemberInfo> {
  return apiRequest<MemberInfo>({
    body,
    method: "POST",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/users`,
  });
}

export function inviteExistingUser(
  tenantId: string,
  body: { account: string; role_ids: string[]; headquarters?: boolean; organization_id?: string | null },
): Promise<MemberInfo> {
  return apiRequest<MemberInfo>({
    body,
    method: "POST",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships/invite`,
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

export function updateTenantMember(
  tenantId: string, memberId: string,
  body: {
    email: string | null;
    phone: string | null;
    display_name: string | null;
    role_ids: string[];
    headquarters?: boolean;
    organization_id?: string | null;
  },
): Promise<MemberInfo> {
  return apiRequest<MemberInfo>({
    body,
    method: "PUT",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships/${encodeURIComponent(memberId)}`,
  });
}

export function deleteTenantMember(tenantId: string, memberId: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships/${encodeURIComponent(memberId)}`,
  });
}

export function resetTenantMemberPassword(
  tenantId: string, memberId: string, newPassword: string,
): Promise<void> {
  return apiRequest<void>({
    body: { new_password: newPassword },
    method: "POST",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships/${encodeURIComponent(memberId)}/reset-password`,
  });
}

export function resetIdentityUserPassword(
  userId: string, newPassword: string,
): Promise<void> {
  return apiRequest<void>({
    body: { new_password: newPassword },
    method: "POST",
    path: `/api/v1/identity/users/${encodeURIComponent(userId)}/reset-password`,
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

export interface TenantManagementInfo {
  id: string;
  code: string;
  name: string;
  status: string;
  description: string | null;
  modules_enabled: string[];
}

export interface TenantListResponse {
  tenants: TenantManagementInfo[];
}

export interface UserMembershipInfo {
  membership_id: string;
  tenant_id: string;
  tenant_name: string;
  status: string;
  roles: string[];
}

export interface IdentityUserInfo {
  id: string;
  email: string | null;
  phone: string | null;
  display_name: string | null;
  status: string;
  platform_roles: string[];
  memberships: UserMembershipInfo[];
  last_login_at: string | null;
  mfa_enabled: boolean;
}

export interface IdentityUserListResponse {
  users: IdentityUserInfo[];
}

export function listManagedTenants(): Promise<TenantListResponse> {
  return apiRequest<TenantListResponse>({ method: "GET", path: "/api/v1/identity/tenants" });
}

export function createManagedTenant(body: {
  code: string;
  name: string;
  description?: string | null;
  modules_enabled: string[];
}): Promise<TenantManagementInfo> {
  return apiRequest<TenantManagementInfo>({
    body,
    method: "POST",
    path: "/api/v1/identity/tenants",
  });
}

export function updateManagedTenant(
  tenantId: string,
  body: { name?: string; description?: string | null; status?: "active" | "suspended" },
): Promise<TenantManagementInfo> {
  return apiRequest<TenantManagementInfo>({
    body,
    method: "PATCH",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}`,
  });
}

export function setTenantModule(
  tenantId: string,
  moduleCode: string,
  enabled: boolean,
): Promise<{ module_code: string; enabled: boolean }> {
  return apiRequest({
    body: { enabled },
    method: "PUT",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/modules/${encodeURIComponent(moduleCode)}`,
  });
}

export function listIdentityUsers(): Promise<IdentityUserListResponse> {
  return apiRequest<IdentityUserListResponse>({ method: "GET", path: "/api/v1/identity/users" });
}

export function createIdentityUser(body: {
  email?: string | null;
  phone?: string | null;
  display_name?: string | null;
  password: string;
}): Promise<IdentityUserInfo> {
  return apiRequest<IdentityUserInfo>({ body, method: "POST", path: "/api/v1/identity/users" });
}

export function updateIdentityUser(
  userId: string,
  body: { email?: string | null; phone?: string | null; display_name?: string | null; status?: "active" | "disabled" },
): Promise<IdentityUserInfo> {
  return apiRequest<IdentityUserInfo>({
    body,
    method: "PATCH",
    path: `/api/v1/identity/users/${encodeURIComponent(userId)}`,
  });
}

export function listPlatformRoles(): Promise<RoleListResponse> {
  return apiRequest<RoleListResponse>({ method: "GET", path: "/api/v1/identity/platform-roles" });
}

export function setPlatformUserRoles(
  userId: string,
  roleIds: string[],
): Promise<IdentityUserInfo> {
  return apiRequest<IdentityUserInfo>({
    body: { role_ids: roleIds },
    method: "PUT",
    path: `/api/v1/identity/users/${encodeURIComponent(userId)}/platform-roles`,
  });
}

export function createTenantMembership(
  tenantId: string,
  identityUserId: string,
  roleIds: string[],
): Promise<MemberInfo> {
  return apiRequest<MemberInfo>({
    body: { identity_user_id: identityUserId, role_ids: roleIds },
    method: "POST",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/memberships`,
  });
}

// ============================================================================
// Admin API (IAM auth)
// ============================================================================

// Types (defined inline since admin schemas may not be in generated OpenAPI types yet)
export interface AdminDashboardSummary {
  task_counts?: Record<string, number>;
  failed_scene_count?: number;
  enabled_style_count?: number;
  lead_counts?: Record<string, number>;
  api_health?: { message?: string; status?: string; };
  recent_render_jobs?: RenderJobListItem[];
  recent_leads?: ConsultLead[];
}
export interface AdminQuotaConfig { daily_free_quota: number; customized_fields: string[]; }
export type QualityGateMode = "off" | "shadow" | "enforce";
export interface AdminRenderingConfig {
  render_job_queue_backend: string;
  render_job_expire_after_minutes: number;
  render_job_expiry_check_interval_seconds: number;
  render_quality_q0_mode: "enforce";
  render_quality_q1_mode: "enforce";
  render_quality_q2_mode: QualityGateMode;
  render_quality_q3_mode: QualityGateMode;
  render_style_reference_mode: "dual_fallback" | "required";
  render_recovery_mode: "off" | "plan_only" | "execute";
  customized_fields: string[];
}
export interface AdminFeatureFlagsConfig {
  consult_lead_enabled: boolean;
  render_retry_enabled: boolean;
  wechat_subscribe_message_enabled: boolean;
  customized_fields: string[];
}
export interface AdminKujialeConfig {
  kujiale_mode: string;
  app_key_configured: boolean;
  app_key_masked: string;
  app_secret_configured: boolean;
  app_secret_masked: string;
  customized_fields: string[];
}
export interface AdminWechatConfig {
  wechat_app_id: string | null;
  wechat_subscribe_template_render_done: string | null;
  app_secret_configured: boolean;
  app_secret_masked: string;
  customized_fields: string[];
}
export interface AdminSmsConfig {
  plan_web_enabled: boolean;
  plan_web_sms_daily_limit: number;
  plan_web_sms_region: string;
  plan_web_sms_sdk_app_id: string | null;
  plan_web_sms_sign_name: string | null;
  plan_web_sms_template_id: string | null;
  plan_web_captcha_app_id: number | null;
  tencent_secret_id_configured: boolean;
  tencent_secret_id_masked: string;
  tencent_secret_key_configured: boolean;
  tencent_secret_key_masked: string;
  captcha_app_secret_key_configured: boolean;
  captcha_app_secret_key_masked: string;
  customized_fields: string[];
}
export interface ProviderConnectionTestResult { provider: string; success: boolean; message: string; }
export interface ConsultLead {
  id: string; render_job_id: string | null; user_plan_id?: string | null; plan_snapshot_id: string | null;
  style_template_id: string | null; render_image_url?: string | null; user_id: string; status: string;
  contact_name: string; phone: string; city: string;
  note: string | null; created_at: string;
}
export interface ConsultLeadDetail extends ConsultLead {
  followups: ConsultLeadFollowUp[];
}
export interface ConsultLeadFollowUp {
  id: string; tenant_id: string; lead_id: string; operator_id: string;
  status: string; note: string | null; created_at: string;
}
export interface UserDetail {
  id: string; openid?: string | null; phone?: string | null; phone_bound: boolean;
  quota: { daily_limit: number; used: number; remaining: number; };
  recent_render_jobs?: RenderJobListItem[]; recent_leads?: ConsultLead[];
}
export type RenderAsset = components["schemas"]["RenderAsset"];
export type AdminRenderJobDetail = components["schemas"]["AdminRenderJobDetail"];
export type RenderJob = components["schemas"]["RenderJob"];
export type RenderJobListItem = components["schemas"]["RenderJobListItem"];
export type RenderJobStatus = components["schemas"]["RenderJobStatus"];
export type RenderAttemptDetail = components["schemas"]["RenderAttemptDetail"];
export type RenderScene = components["schemas"]["RenderScene"];
export type RenderSceneExecutionDetail = components["schemas"]["RenderSceneExecutionDetail"];
export type RenderSceneStatus = components["schemas"]["RenderSceneStatus"];
export type AiModelCreate = components["schemas"]["AiModelCreate"];
export type AiModelPreset = components["schemas"]["AiModelPreset"];
export type AiModelResponse = components["schemas"]["AiModelResponse"];
export type AiModelTestResult = components["schemas"]["AiModelTestResult"];
export type AiModelDiscoverRequest = components["schemas"]["AiModelDiscoverRequest"];
export type AiModelDiscoverResponse = components["schemas"]["AiModelDiscoverResponse"];
export type AiModelUpdate = components["schemas"]["AiModelUpdate"];
export type AdminUser = components["schemas"]["UserListItem"];
export type AdminUserPage = components["schemas"]["UserPage"];
export type StyleTemplate = components["schemas"]["StyleTemplate"];
export interface UpdateAdminFeatureFlagsConfigRequest {
  consult_lead_enabled?: boolean;
  render_retry_enabled?: boolean;
  wechat_subscribe_message_enabled?: boolean;
}
export interface UpdateAdminKujialeConfigRequest { kujiale_mode?: string; app_key?: string; app_secret?: string; }
export interface UpdateAdminWechatConfigRequest { wechat_app_id?: string; wechat_app_secret?: string; wechat_subscribe_template_render_done?: string; }
export interface UpdateAdminSmsConfigRequest {
  plan_web_enabled?: boolean;
  plan_web_sms_daily_limit?: number;
  plan_web_sms_region?: string;
  plan_web_tencent_secret_id?: string;
  plan_web_tencent_secret_key?: string;
  plan_web_sms_sdk_app_id?: string;
  plan_web_sms_sign_name?: string;
  plan_web_sms_template_id?: string;
  plan_web_captcha_app_id?: number;
  plan_web_captcha_app_secret_key?: string;
}
export interface UpdateAdminQuotaConfigRequest { daily_free_quota?: number; }
export interface UpdateAdminRenderingConfigRequest {
  render_job_expire_after_minutes?: number;
  render_job_expiry_check_interval_seconds?: number;
  render_quality_q2_mode?: QualityGateMode;
  render_quality_q3_mode?: QualityGateMode;
  render_style_reference_mode?: "dual_fallback" | "required";
}
export interface UpdateConsultLeadRequest { status?: string | null; follow_up_note?: string | null; }
export interface UpdateStyleTemplateRequest { name?: string | null; description?: string | null; enabled?: boolean | null; prompt_config?: Record<string, unknown> | null; style_kit_config?: Record<string, unknown> | null; }
export interface StylePromptPreviewRequest {
  style_name: string;
  room_type?: string;
  prompt_config?: Record<string, unknown>;
  style_kit_config?: Record<string, unknown> | null;
  scene_spec?: Record<string, unknown>;
}
export interface StylePromptPreviewResponse {
  context_mode: "style_fragment" | "frozen_scene";
  prompt: string;
  negative_prompt: string;
  prompt_template_version: string;
  prompt_template_hash: string;
  style_kit_compiler_version: string;
  warnings: string[];
  scene_spec_content_hash: string | null;
  camera_hash: string | null;
  room_type: string | null;
}
export type StyleReferenceAssetStatus = "draft" | "active" | "inactive";
export interface StyleReferenceAsset {
  id: string;
  tenant_id: string;
  style_template_id: string;
  room_family: string;
  object_path: string;
  content_hash: string;
  mime_type: string;
  width: number;
  height: number;
  byte_size: number;
  revision: number;
  status: StyleReferenceAssetStatus;
  source_name: string | null;
  source_url: string | null;
  license_name: string | null;
  preview_url: string | null;
  created_at: string;
  updated_at: string;
}
export interface CreateStyleReferenceAssetRequest {
  room_family: string;
  image_base64: string;
  mime_type: "image/png" | "image/jpeg" | "image/webp";
  source_name?: string | null;
  source_url?: string | null;
  license_name?: string | null;
}
export interface UpdateStyleReferenceAssetRequest {
  status?: StyleReferenceAssetStatus;
  license_name?: string | null;
}

// Admin Dashboard
export function getAdminDashboardSummary(): Promise<AdminDashboardSummary> {
  return apiRequest({ method: "GET", path: "/api/v1/admin/dashboard/summary" });
}

// Admin Config
export function getAdminQuotaConfig(): Promise<AdminQuotaConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/quota" }); }
export function updateAdminQuotaConfig(body: UpdateAdminQuotaConfigRequest): Promise<AdminQuotaConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/quota" }); }
export function getAdminRenderingConfig(): Promise<AdminRenderingConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/rendering" }); }
export function updateAdminRenderingConfig(body: UpdateAdminRenderingConfigRequest): Promise<AdminRenderingConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/rendering" }); }
export function getAdminFeatureFlagsConfig(): Promise<AdminFeatureFlagsConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/feature-flags" }); }
export function updateAdminFeatureFlagsConfig(body: UpdateAdminFeatureFlagsConfigRequest): Promise<AdminFeatureFlagsConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/feature-flags" }); }
export function getAdminKujialeConfig(): Promise<AdminKujialeConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/kujiale" }); }
export function updateAdminKujialeConfig(body: UpdateAdminKujialeConfigRequest): Promise<AdminKujialeConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/kujiale" }); }
export function testAdminKujialeConfig(): Promise<ProviderConnectionTestResult> { return apiRequest({ method: "POST", path: "/api/v1/admin/config/kujiale/test" }); }
export function getAdminWechatConfig(): Promise<AdminWechatConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/wechat" }); }
export function updateAdminWechatConfig(body: UpdateAdminWechatConfigRequest): Promise<AdminWechatConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/wechat" }); }
export function getAdminSmsConfig(): Promise<AdminSmsConfig> { return apiRequest({ method: "GET", path: "/api/v1/admin/config/sms" }); }
export function updateAdminSmsConfig(body: UpdateAdminSmsConfigRequest): Promise<AdminSmsConfig> { return apiRequest({ body, method: "PATCH", path: "/api/v1/admin/config/sms" }); }
export function resetAdminConfigFields(group: string, fields: string[]): Promise<{ ok: boolean }> { return apiRequest({ body: { fields }, method: "POST", path: `/api/v1/admin/config/${group}/reset` }); }

// Admin AI Models
export function listAdminAiModelPresets(): Promise<AiModelPreset[]> {
  return apiRequest({ method: "GET", path: "/api/v1/admin/ai-model-presets" });
}
export function listAdminAiModels(): Promise<AiModelResponse[]> {
  return apiRequest({ method: "GET", path: "/api/v1/admin/ai-models" });
}
export function discoverAdminAiModels(
  body: AiModelDiscoverRequest,
): Promise<AiModelDiscoverResponse> {
  return apiRequest({ body, method: "POST", path: "/api/v1/admin/ai-models/discover" });
}
export function createAdminAiModel(body: AiModelCreate): Promise<AiModelResponse> {
  return apiRequest({ body, method: "POST", path: "/api/v1/admin/ai-models" });
}
export function updateAdminAiModel(id: string, body: AiModelUpdate): Promise<AiModelResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/admin/ai-models/${encodeURIComponent(id)}`,
  });
}
export function deleteAdminAiModel(id: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/admin/ai-models/${encodeURIComponent(id)}`,
  });
}
export function testAdminAiModelConnection(id: string): Promise<AiModelTestResult> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/ai-models/${encodeURIComponent(id)}/test-connection`,
  });
}
export function testAdminAiModelGeneration(id: string): Promise<AiModelTestResult> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/ai-models/${encodeURIComponent(id)}/test-generation`,
  });
}
export function setAdminAiModelDefault(id: string): Promise<AiModelResponse> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/ai-models/${encodeURIComponent(id)}/set-default`,
  });
}

// Admin Users
export function searchAdminUsers(body: components["schemas"]["UserSearchRequest"]): Promise<AdminUserPage> {
  return apiRequest({ method: "POST", path: "/api/v1/admin/users/search", body });
}
export function getAdminUser(userId: string): Promise<UserDetail> { return apiRequest({ method: "GET", path: `/api/v1/admin/users/${encodeURIComponent(userId)}` }); }

// Admin Render Jobs
export function listAdminRenderJobs(): Promise<RenderJob[]> { return apiRequest({ method: "GET", path: "/api/v1/admin/render-jobs" }); }
export function getAdminRenderJob(jobId: string): Promise<AdminRenderJobDetail> { return apiRequest({ method: "GET", path: `/api/v1/admin/render-jobs/${encodeURIComponent(jobId)}` }); }

// Admin Leads
export function listAdminLeads(query: Record<string, string | undefined> = {}): Promise<ConsultLead[]> { return apiRequest({ method: "GET", path: "/api/v1/admin/leads", query }); }
export function getAdminLead(leadId: string): Promise<ConsultLeadDetail> { return apiRequest({ method: "GET", path: `/api/v1/admin/leads/${encodeURIComponent(leadId)}` }); }
export function updateAdminLead(leadId: string, body: UpdateConsultLeadRequest): Promise<ConsultLeadDetail> { return apiRequest({ body, method: "PATCH", path: `/api/v1/admin/leads/${encodeURIComponent(leadId)}` }); }

export interface SupportRoleLabel {
  code: string;
  name: string;
}
export interface SupportMessage {
  id: string;
  author_kind: "user" | "staff";
  author_display_name: string;
  body: string;
  created_at: string;
}
export interface SupportTicketSummary {
  id: string;
  subject: string;
  status: "pending" | "replied" | "closed";
  submitter_user_id: string;
  submitter_display_name: string;
  roles: SupportRoleLabel[];
  created_at: string;
  updated_at: string;
}
export interface SupportTicketDetail extends SupportTicketSummary {
  messages: SupportMessage[];
}
export function listMySupportTickets(): Promise<SupportTicketSummary[]> {
  return apiRequest({ method: "GET", path: "/api/v1/support/tickets" });
}
export function createSupportTicket(body: { subject: string; body: string }): Promise<SupportTicketDetail> {
  return apiRequest({ body, method: "POST", path: "/api/v1/support/tickets" });
}
export function getMySupportTicket(ticketId: string): Promise<SupportTicketDetail> {
  return apiRequest({ method: "GET", path: `/api/v1/support/tickets/${encodeURIComponent(ticketId)}` });
}
export function addSupportMessage(ticketId: string, body: string): Promise<SupportTicketDetail> {
  return apiRequest({
    body: { body },
    method: "POST",
    path: `/api/v1/support/tickets/${encodeURIComponent(ticketId)}/messages`,
  });
}
export function listAdminSupportTickets(): Promise<SupportTicketSummary[]> {
  return apiRequest({ method: "GET", path: "/api/v1/admin/support/tickets" });
}
export function getAdminSupportTicket(ticketId: string): Promise<SupportTicketDetail> {
  return apiRequest({
    method: "GET",
    path: `/api/v1/admin/support/tickets/${encodeURIComponent(ticketId)}`,
  });
}
export function replyAdminSupportTicket(ticketId: string, body: string): Promise<SupportTicketDetail> {
  return apiRequest({
    body: { body },
    method: "POST",
    path: `/api/v1/admin/support/tickets/${encodeURIComponent(ticketId)}/replies`,
  });
}
export function closeAdminSupportTicket(ticketId: string): Promise<SupportTicketDetail> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/support/tickets/${encodeURIComponent(ticketId)}/close`,
  });
}

// Style Templates (admin)
export interface CreateStyleTemplateRequest {
  code: string;
  name: string;
  description?: string;
  enabled?: boolean;
  prompt_config?: Record<string, unknown>;
  base_template_id?: string | null;
  style_kit_config?: Record<string, unknown> | null;
}
export function listStyleTemplates(): Promise<StyleTemplate[]> { return apiRequest({ method: "GET", path: "/api/v1/admin/style-templates" }); }
export interface StyleTemplateOption { id: string; code: string; name: string; enabled: boolean; }
export function listStyleTemplateOptions(): Promise<StyleTemplateOption[]> { return apiRequest({ method: "GET", path: "/api/v1/admin/style-templates/options" }); }
export function createStyleTemplate(body: CreateStyleTemplateRequest): Promise<StyleTemplate> { return apiRequest({ body, method: "POST", path: "/api/v1/admin/style-templates" }); }
export function updateStyleTemplate(templateId: string, body: UpdateStyleTemplateRequest): Promise<StyleTemplate> { return apiRequest({ body, method: "PATCH", path: `/api/v1/admin/style-templates/${encodeURIComponent(templateId)}` }); }
export function listStyleReferenceAssets(templateId: string, roomFamily?: string): Promise<StyleReferenceAsset[]> {
  return apiRequest({
    method: "GET",
    path: `/api/v1/admin/style-templates/${encodeURIComponent(templateId)}/style-reference-assets`,
    query: roomFamily ? { room_family: roomFamily } : {},
  });
}
export function createStyleReferenceAsset(
  templateId: string,
  body: CreateStyleReferenceAssetRequest,
): Promise<StyleReferenceAsset> {
  return apiRequest({
    body,
    method: "POST",
    path: `/api/v1/admin/style-templates/${encodeURIComponent(templateId)}/style-reference-assets`,
  });
}
export function updateStyleReferenceAsset(
  assetId: string,
  body: UpdateStyleReferenceAssetRequest,
): Promise<StyleReferenceAsset> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/admin/style-reference-assets/${encodeURIComponent(assetId)}`,
  });
}
export function deleteStyleReferenceAsset(assetId: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/admin/style-reference-assets/${encodeURIComponent(assetId)}`,
  });
}

// Platform global style templates & covers (STYLE-COVER-001-P1, platform scope)
export type SetStyleCoverRequest = components["schemas"]["SetStyleCoverRequest"];
export type StyleCoverResponse = components["schemas"]["StyleCoverResponse"];
export function listPlatformStyleTemplates(): Promise<StyleTemplate[]> {
  return apiRequest({ method: "GET", path: "/api/v1/platform/style-templates" });
}
export function createPlatformStyleTemplate(body: CreateStyleTemplateRequest): Promise<StyleTemplate> {
  return apiRequest({ body, method: "POST", path: "/api/v1/platform/style-templates" });
}
export function updatePlatformStyleTemplate(
  templateId: string,
  body: UpdateStyleTemplateRequest,
): Promise<StyleTemplate> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/platform/style-templates/${encodeURIComponent(templateId)}`,
  });
}
export function previewPlatformStylePrompt(
  body: StylePromptPreviewRequest,
): Promise<StylePromptPreviewResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/platform/style-templates/prompt-preview",
  });
}
export function setPlatformStyleCover(
  templateId: string,
  body: SetStyleCoverRequest,
): Promise<StyleCoverResponse> {
  return apiRequest({
    body,
    method: "PUT",
    path: `/api/v1/platform/style-templates/${encodeURIComponent(templateId)}/cover`,
  });
}
export function clearPlatformStyleCover(templateId: string, ifMatch: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/platform/style-templates/${encodeURIComponent(templateId)}/cover`,
    headers: { "If-Match": ifMatch },
  });
}

// Design assets (production COS / local S3-compatible storage stays behind the API)
export interface DesignAssetLod {
  id: string;
  purpose: "plan_2d" | "preview" | "render";
  format: string;
  content_version: string;
  object_path?: string | null;
  preview_url?: string | null;
  mime_type?: string | null;
  content_hash?: string | null;
  byte_size?: number | null;
  quality_status: string;
}

export interface DesignAssetSource {
  file_name: string;
  format: "fbx" | "obj" | "zip";
  mime_type: string;
  object_path: string;
  content_hash: string;
  byte_size: number;
}

export interface DesignAssetDerivationJob {
  id: string;
  status: string;
  current_stage: string;
  source_content_hash: string;
  profile_version: string;
  profile_hash: string;
  attempt_count: number;
  max_attempts: number;
  retryable: boolean;
  error_code?: string | null;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface DesignAssetArtifact {
  id: string;
  derivation_job_id: string;
  purpose: string;
  variant: string;
  format: string;
  mime_type: string;
  object_path: string;
  preview_url?: string | null;
  content_hash: string;
  byte_size: number;
  triangle_count?: number | null;
  vertex_count?: number | null;
  material_count?: number | null;
  draw_call_count?: number | null;
  max_texture_edge_px?: number | null;
  max_image_edge_px?: number | null;
  profile_version: string;
  profile_hash: string;
  quality_status: string;
  created_at: string;
}

export interface DesignAssetValidationReport {
  id: string;
  derivation_job_id: string;
  artifact_id?: string | null;
  report_key: string;
  scope: string;
  status: string;
  profile_version: string;
  profile_hash: string;
  issues: unknown[];
  metrics: Record<string, unknown>;
  report_hash: string;
  created_at: string;
}

export interface DesignAssetSourceUploadIntent {
  id: string;
  status: "pending" | "completed" | "expired";
  upload_url?: string | null;
  object_path: string;
  required_headers: Record<string, string>;
  expires_at: string;
}

export interface CreateDesignAssetSourceUploadIntentRequest {
  file_name: string;
  mime_type: string;
  byte_size: number;
  idempotency_key: string;
}

export interface DesignAssetVersion {
  id: string;
  content_version: string;
  status: string;
  license_status: string;
  license_name?: string | null;
  license_source_url?: string | null;
  quality_status: string;
  width_mm?: number | null;
  depth_mm?: number | null;
  height_mm?: number | null;
  default_orientation_deg: number;
  source_uri?: string | null;
  source_registry?: string | null;
  source?: DesignAssetSource | null;
  canonical_frame_version?: number | null;
  canonical_bounds_json?: Record<string, unknown> | null;
  canonical_forward_axis?: string | null;
  lods: DesignAssetLod[];
  derivation_jobs: DesignAssetDerivationJob[];
  artifacts: DesignAssetArtifact[];
  validation_reports: DesignAssetValidationReport[];
  missing_purposes: string[];
  activation_issue?: { code: string; message: string } | null;
  created_at: string;
  updated_at: string;
}

export interface DesignAsset {
  id: string;
  code: string;
  name: string;
  semantic_category: string;
  applicable_room_type_codes: string[];
  classification_editable: boolean;
  room_scope_editable: boolean;
  asset_kind: string;
  status: string;
  active_content_version?: string | null;
  working_content_version?: string | null;
  projected_version_id?: string | null;
  quality_status: string;
  license_status: string;
  layout_ready: boolean;
  resolver_ready: boolean;
  source_ready: boolean;
  catalog_ready: boolean;
  mobile_ready: boolean;
  ai_ready: boolean;
  derivation_status: string;
  missing_purposes: string[];
  activation_issue?: { code: string; message: string } | null;
  style_template_ids?: string[];
  updated_at: string;
  version?: DesignAssetVersion | null;
}

export interface UpdateDesignAssetRequest {
  name?: string;
  semantic_category?: string;
  applicable_room_type_codes?: string[];
  style_template_ids?: string[];
}

export interface CreateDesignAssetRequest {
  name: string;
  semantic_category: string;
  applicable_room_type_codes?: string[];
  default_orientation_deg?: number;
  license_name?: string | null;
  license_source_url?: string | null;
  source_uri?: string | null;
  source_registry?: string | null;
  canonical_frame_version?: number | null;
  source_to_canonical_matrix_json?: number[] | null;
  canonical_bounds_json?: Record<string, unknown> | null;
  canonical_forward_axis?: string | null;
}

export interface DesignAssetSemanticCategory {
  code: string;
  label: string;
  layout_category: string | null;
  aliases: string[];
  enabled: boolean;
  custom: boolean;
  recommended_contexts?: DesignAssetRecommendedContext[];
  recommendation_source?: "system_registry" | "layout_category_mapping" | "none";
  recommendation_status?: "provided" | "unmapped";
  recommendation_version?: string | null;
}

export interface DesignAssetRecommendedContext {
  room_type_code: string;
  room_type_label: string;
  zone_type_code: string | null;
  zone_type_label: string | null;
  priority: number;
}

export interface DesignAssetSemanticCategoryCatalog {
  schema_version: "design-asset-semantic-categories-v2";
  layout_categories: string[];
  room_types: DesignAssetRoomType[];
  categories: DesignAssetSemanticCategory[];
}

export interface DesignAssetRoomType {
  code: string;
  label: string;
}

export interface CreateSemanticCategoryRequest {
  code?: string;
  label: string;
  layout_category?: string | null;
  aliases?: string[];
}

export interface UpdateSemanticCategoryRequest {
  label?: string;
  layout_category?: string | null;
  aliases?: string[];
  enabled?: boolean;
}

export function listDesignAssets(query: Record<string, string | undefined> = {}): Promise<DesignAsset[]> {
  return apiRequest({ method: "GET", path: "/api/v1/admin/design-assets", query });
}
export function getDesignAsset(assetId: string): Promise<DesignAsset> {
  return apiRequest({ method: "GET", path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}` });
}
export function createDesignAsset(body: CreateDesignAssetRequest): Promise<DesignAsset> {
  return apiRequest({ body, method: "POST", path: "/api/v1/admin/design-assets" });
}
export function updateDesignAsset(assetId: string, body: UpdateDesignAssetRequest): Promise<DesignAsset> {
  return apiRequest({ body, method: "PATCH", path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}` });
}
export function getDesignAssetSemanticCategories(): Promise<DesignAssetSemanticCategoryCatalog> {
  return apiRequest({ method: "GET", path: "/api/v1/admin/design-assets/semantic-categories" });
}
export function createSemanticCategory(body: CreateSemanticCategoryRequest): Promise<DesignAssetSemanticCategory> {
  return apiRequest({ body, method: "POST", path: "/api/v1/admin/design-assets/semantic-categories" });
}
export function updateSemanticCategory(code: string, body: UpdateSemanticCategoryRequest): Promise<DesignAssetSemanticCategory> {
  return apiRequest({ body, method: "PATCH", path: `/api/v1/admin/design-assets/semantic-categories/${encodeURIComponent(code)}` });
}
export function deleteSemanticCategory(code: string): Promise<void> {
  return apiRequest({ method: "DELETE", path: `/api/v1/admin/design-assets/semantic-categories/${encodeURIComponent(code)}` });
}
export function deleteDesignAsset(assetId: string): Promise<void> {
  return apiRequest({ method: "DELETE", path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}` });
}
export function retireDesignAsset(assetId: string, reason: string): Promise<DesignAsset> {
  return apiRequest({
    body: { reason },
    method: "POST",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/retire`,
  });
}
export function activateDesignAsset(assetId: string, versionId: string): Promise<DesignAsset> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/activate`,
  });
}
export function reviewDesignAsset(
  assetId: string,
  versionId: string,
  body: { decision: "passed" | "failed"; note?: string },
): Promise<DesignAsset> {
  return apiRequest({
    body,
    method: "POST",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/quality-reviews`,
  });
}
export function createDesignAssetSourceUploadIntent(
  assetId: string,
  versionId: string,
  body: CreateDesignAssetSourceUploadIntentRequest,
): Promise<DesignAssetSourceUploadIntent> {
  return apiRequest({
    body,
    method: "POST",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/source-upload-intents`,
  });
}
export async function uploadDesignAssetSourceFile(
  intent: DesignAssetSourceUploadIntent,
  file: File,
): Promise<void> {
  if (intent.status !== "pending" || !intent.upload_url) {
    throw new ApiClientError("源文件上传凭证不可用，请重新选择文件", 409);
  }
  const response = await fetch(intent.upload_url, {
    method: "PUT",
    headers: intent.required_headers,
    body: file,
  });
  if (!response.ok) {
    throw new ApiClientError(`源文件直传失败（${response.status}）`, response.status);
  }
}
export function completeDesignAssetSourceUpload(
  assetId: string,
  versionId: string,
  uploadIntentId: string,
): Promise<DesignAsset> {
  return apiRequest({
    body: { upload_intent_id: uploadIntentId },
    method: "POST",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/source-upload-completions`,
  });
}
export function listDesignAssetDerivationJobs(
  assetId: string,
  versionId: string,
): Promise<DesignAssetDerivationJob[]> {
  return apiRequest({
    method: "GET",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/derivation-jobs`,
  });
}
export function retryDesignAssetDerivationJob(
  assetId: string,
  versionId: string,
  jobId: string,
): Promise<DesignAssetDerivationJob> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/derivation-jobs/${encodeURIComponent(jobId)}/retry`,
  });
}
export async function uploadDesignAssetLod(
  assetId: string,
  versionId: string,
  purpose: DesignAssetLod["purpose"],
  file: File,
): Promise<DesignAsset> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/api/v1/admin/design-assets/${encodeURIComponent(assetId)}/versions/${encodeURIComponent(versionId)}/lods/${purpose}`,
    {
      method: "POST",
      headers: {
        "Content-Type": file.type || "application/octet-stream",
        "X-File-Name": encodeURIComponent(file.name),
      },
      body: file,
    },
    true,
    false,
  );
  const data = await parseResponse(response);
  if (!response.ok) throw new ApiClientError(formatApiError(response.status, data), response.status, data);
  return data as DesignAsset;
}
