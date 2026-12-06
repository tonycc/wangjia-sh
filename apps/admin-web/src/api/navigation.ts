import { apiRequest } from "./client";

export interface NavigationEntry {
  key: string;
  kind: "group" | "item";
  parent_key: string | null;
  default_label: string;
  label: string;
}

export interface NavigationResponse {
  entries: NavigationEntry[];
  group_order?: string[];
}

export interface UpdateNavigationPayload {
  labels: Record<string, string>;
  group_order?: string[];
}

export function getNavigation(tenantId: string): Promise<NavigationResponse> {
  return apiRequest<NavigationResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/navigation`,
  });
}

export function updateNavigation(
  tenantId: string,
  payload: UpdateNavigationPayload,
): Promise<NavigationResponse> {
  return apiRequest<NavigationResponse>({
    body: payload,
    method: "PUT",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/navigation`,
  });
}
