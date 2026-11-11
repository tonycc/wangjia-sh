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
}

export function getNavigation(tenantId: string): Promise<NavigationResponse> {
  return apiRequest<NavigationResponse>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/navigation`,
  });
}

export function updateNavigation(
  tenantId: string,
  labels: Record<string, string>,
): Promise<NavigationResponse> {
  return apiRequest<NavigationResponse>({
    body: { labels },
    method: "PUT",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/navigation`,
  });
}
