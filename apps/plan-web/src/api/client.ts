import type { components } from "@tonycc/api-client";

type Schemas = components["schemas"];
export type User = Schemas["PlanWebUser"];
export type Areas = Schemas["FloorPlanAreaCatalog"];
export type Community = Schemas["FloorPlanCommunitySearchResult"];
export type FloorPlan = Schemas["FloorPlanSearchResult"];
export type FloorPlanPage = Schemas["FloorPlanSearchResponse"];
export type ImportedFloorPlan = Schemas["PlanWebImportedFloorPlan"];
export type LayoutSeed = Schemas["PlanLayoutSeed"];
export type FurnitureCatalog = Schemas["PlanFurnitureCatalogResponse"];
export type PlanDocument = Schemas["PlanDocument"];
export type UserPlan = Schemas["UserPlanView"];
export type UserPlanPage = Schemas["UserPlanPage"];
export type UserPlanSaved = Schemas["UserPlanSaved"];
export type SmsPurpose = Schemas["SmsCodePurpose"];
export type StyleTemplate = Schemas["StyleTemplate"];
export type QuotaSummary = Schemas["QuotaSummary"];
export type RenderJob = Schemas["RenderJob"];
export type RenderJobListItem = Schemas["RenderJobListItem"];
export interface CreateDirectRenderJobPayload {
  plan_id?: string | null;
  user_plan_id?: string | null;
  structure_snapshot_id?: string | null;
  floor_plan_snapshot_id?: string | null;
  room_id: string;
  room_type?: string;
  room_label: string;
  focal_zone?: string | null;
  style_template_id: string;
  clay_categories?: string[];
  user_prompt?: string | null;
  parent_job_id?: string | null;
}
export type CreateConsultLeadRequest = Schemas["CreateConsultLeadRequest"];
export type ConsultLead = Schemas["ConsultLead"];

/** message 可直接展示给用户。 */
export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

const BASE = "/api/v1/plan-web";
const TIMEOUT_MS = 60_000;

async function request<T>(method: string, path: string, options: { query?: Record<string, unknown>; body?: unknown } = {}): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  }
  // 较旧的浏览器没有 URLSearchParams.size。
  const search = query.toString();
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}${search && `?${search}`}`, {
      method,
      headers: options.body === undefined ? undefined : { "content-type": "application/json" },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      // 会话只在 HttpOnly Cookie 中，页面与接口同源。
      credentials: "same-origin",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    throw new ApiError(0, "NETWORK", "网络连接失败，请检查网络后重试");
  }
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (response.ok) return body as T;
  const detail = (body as { detail?: { code?: string; message?: string } } | null)?.detail;
  throw new ApiError(response.status, detail?.code ?? "UNKNOWN", detail?.message ?? "服务暂不可用，请稍后重试");
}

async function requestForm<T>(
  path: string,
  form: FormData,
  headers?: Record<string, string>,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers,
      body: form,
      credentials: "same-origin",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    throw new ApiError(0, "NETWORK", "网络连接失败，请检查网络后重试");
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.ok) return body as T;
  const detail = (body as { detail?: { code?: string; message?: string } | string } | null)?.detail;
  if (typeof detail === "string") {
    throw new ApiError(response.status, "ERROR", detail);
  }
  throw new ApiError(
    response.status,
    detail?.code ?? "UNKNOWN",
    detail?.message ?? "服务暂不可用，请稍后重试",
  );
}

const segment = encodeURIComponent;

export const api = {
  captchaConfig: () => request<Schemas["CaptchaConfig"]>("GET", "/auth/captcha"),
  sendCode: (phone: string, purpose: SmsPurpose, captcha: { ticket: string; randstr: string }) =>
    request<Schemas["SmsCodeSent"]>("POST", "/auth/sms-codes", {
      body: { phone, purpose, captcha_ticket: captcha.ticket, captcha_randstr: captcha.randstr },
    }),
  login: (phone: string, code: string) => request<User>("POST", "/auth/login", { body: { phone, code } }),
  logout: () => request<void>("POST", "/auth/logout"),
  me: () => request<User>("GET", "/me"),
  deleteAccount: (phone: string, code: string) => request<void>("DELETE", "/me", { body: { phone, code } }),

  areas: () => request<Areas>("GET", "/floorplans/areas"),
  searchCommunities: (areaId: number, keyword: string) =>
    request<Community[]>("GET", "/floorplans/communities/search", { query: { area_id: areaId, keyword } }),
  searchFloorPlans: (query: { area_id: number; keyword?: string; community_id?: string; spec_type?: number | null; area_type?: number | null; start?: number; num?: number }) =>
    request<FloorPlanPage>("GET", "/floorplans/search", { query }),
  importFloorPlan: (planId: string) => request<ImportedFloorPlan>("POST", `/floorplans/${segment(planId)}/snapshots`),
  layoutSeed: async (snapshotId: string): Promise<LayoutSeed | null> => {
    try {
      return await request<LayoutSeed>("GET", `/layout-seeds/${segment(snapshotId)}`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  },
  furnitureCatalog: () => request<FurnitureCatalog>("GET", "/furniture-catalog"),

  listPlans: (page = 1) => request<UserPlanPage>("GET", "/plans", { query: { page } }),
  getPlan: (id: string) => request<UserPlan>("GET", `/plans/${segment(id)}`),
  savePlan: (id: string, document: PlanDocument, expectedVersion: number | null) =>
    request<UserPlanSaved>("PUT", `/plans/${segment(id)}`, { body: { expected_version: expectedVersion, document } }),
  deletePlan: (id: string) => request<void>("DELETE", `/plans/${segment(id)}`),

  listStyles: () => request<StyleTemplate[]>("GET", "/styles"),
  getQuota: () => request<QuotaSummary>("GET", "/quota"),
  createRenderJob: (
    payload: CreateDirectRenderJobPayload,
    baseImage?: Blob | null,
    idempotencyKey?: string,
    previewImage?: Blob | null,
  ) => {
    const form = new FormData();
    form.append("payload", JSON.stringify(payload));
    if (baseImage) {
      form.append("base_image", baseImage, "base.jpg");
    }
    if (previewImage) {
      form.append("preview_image", previewImage, "preview.jpg");
    }
    return requestForm<RenderJob>(
      "/render-jobs",
      form,
      idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    );
  },
  listRenderJobs: (userPlanId?: string) =>
    request<RenderJobListItem[]>("GET", "/render-jobs", { query: { user_plan_id: userPlanId } }),
  getRenderJob: (jobId: string) => request<RenderJob>("GET", `/render-jobs/${segment(jobId)}`),
  createLead: (body: CreateConsultLeadRequest) =>
    request<ConsultLead>("POST", "/leads", { body }),
};
