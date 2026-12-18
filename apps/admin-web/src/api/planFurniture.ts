import type { components } from "../../../../packages/api-client/src/generated/schema";
import { apiRequest, apiUpload } from "./client";

export type PlanFurnitureImageUploadResponse =
  components["schemas"]["PlanFurnitureImageUploadResponse"];
export type PlanFurnitureCategoryOption =
  components["schemas"]["PlanFurnitureCategoryOption"];
export type PlanFurnitureItemView = components["schemas"]["PlanFurnitureItemView"];
export type PlanFurnitureCreateRequest =
  components["schemas"]["PlanFurnitureCreateRequest"];
export type PlanFurnitureUpdateRequest =
  components["schemas"]["PlanFurnitureUpdateRequest"];
export type PlanFurnitureCatalogItem =
  components["schemas"]["PlanFurnitureCatalogItem"];
export type PlanFurniture3DAssetCatalogItem =
  components["schemas"]["PlanFurniture3DAssetCatalogItem"];
export type PlanFurnitureCatalogResponse =
  components["schemas"]["PlanFurnitureCatalogResponse"];
export type PlanFurnitureResizeMode =
  components["schemas"]["PlanFurnitureItemView"]["resize_mode"];
export type PlanFurnitureSourceKind =
  components["schemas"]["PlanFurnitureItemView"]["source_kind"];

export async function listPlanFurnitureCategories(): Promise<PlanFurnitureCategoryOption[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/admin/plan-furniture/categories",
  });
}

export async function listPlanFurnitureItems(query?: {
  status?: string;
  semantic_category?: string;
  source_kind?: string;
  keyword?: string;
  has_3d_asset?: boolean;
}): Promise<PlanFurnitureItemView[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/admin/plan-furniture",
    query: {
      status: query?.status || undefined,
      semantic_category: query?.semantic_category || undefined,
      source_kind: query?.source_kind || undefined,
      keyword: query?.keyword || undefined,
      has_3d_asset:
        query?.has_3d_asset === undefined ? undefined : String(query.has_3d_asset),
    },
  });
}

export async function uploadPlanFurnitureImage(
  file: File,
): Promise<PlanFurnitureImageUploadResponse> {
  const body = new FormData();
  body.append("file", file, file.name);
  return apiUpload({
    method: "POST",
    path: "/api/v1/admin/plan-furniture/image-uploads",
    body,
  });
}

export async function createPlanFurnitureItem(
  body: PlanFurnitureCreateRequest,
): Promise<PlanFurnitureItemView> {
  return apiRequest({
    method: "POST",
    path: "/api/v1/admin/plan-furniture",
    body,
  });
}

export async function updatePlanFurnitureItem(
  itemId: string,
  body: PlanFurnitureUpdateRequest,
): Promise<PlanFurnitureItemView> {
  return apiRequest({
    method: "PATCH",
    path: `/api/v1/admin/plan-furniture/${encodeURIComponent(itemId)}`,
    body,
  });
}

export async function publishPlanFurnitureItem(
  itemId: string,
): Promise<PlanFurnitureItemView> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/plan-furniture/${encodeURIComponent(itemId)}/publish`,
  });
}

export async function retirePlanFurnitureItem(
  itemId: string,
): Promise<PlanFurnitureItemView> {
  return apiRequest({
    method: "POST",
    path: `/api/v1/admin/plan-furniture/${encodeURIComponent(itemId)}/retire`,
  });
}

export async function deletePlanFurnitureItem(itemId: string): Promise<void> {
  await apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/admin/plan-furniture/${encodeURIComponent(itemId)}`,
  });
}

export async function fetchPublishedPlanFurnitureCatalog(): Promise<PlanFurnitureCatalogResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/admin/plan-furniture/published-catalog",
  });
}
