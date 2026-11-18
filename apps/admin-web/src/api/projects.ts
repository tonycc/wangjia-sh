import type { components } from "../../../../packages/api-client/src/generated/schema";
import { apiRequest } from "./client";

export type ProjectResponse = components["schemas"]["ProjectResponse"];
export type ProjectCreateInput = components["schemas"]["ProjectCreate"];
export type ProjectUpdateInput = components["schemas"]["ProjectUpdate"];
export type ProjectProductResponse = components["schemas"]["ProjectProductResponse"];
export type ProductCatalogItemResponse = components["schemas"]["ProductCatalogItemResponse"];
export type ProductCatalogFilterOptionsResponse =
  components["schemas"]["ProductCatalogFilterOptionsResponse"];
export type ProjectProductAddInput = components["schemas"]["ProjectProductAdd"];
export type ProjectProductCodeUpdateInput =
  components["schemas"]["ProjectProductCodeUpdate"];

export function listProjects(keyword?: string): Promise<ProjectResponse[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/projects",
    query: { keyword },
  });
}

export type DesignSupplierOption = components["schemas"]["DesignSupplierOption"];

export function listDesignSuppliers(): Promise<DesignSupplierOption[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/projects/design-suppliers",
  });
}

export function previewProjectCode(): Promise<components["schemas"]["ProjectCodePreviewResponse"]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/projects/next-code",
  });
}

export function createProject(body: ProjectCreateInput): Promise<ProjectResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/projects",
  });
}

export function getProject(projectId: string): Promise<ProjectResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/projects/" + encodeURIComponent(projectId),
  });
}

export function updateProject(
  projectId: string,
  body: ProjectUpdateInput,
): Promise<ProjectResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path: "/api/v1/supply/projects/" + encodeURIComponent(projectId),
  });
}

export function listProjectProducts(
  projectId: string,
  keyword?: string,
): Promise<ProjectProductResponse[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/projects/" + encodeURIComponent(projectId) + "/products",
    query: { keyword },
  });
}

export function listProjectProductFilterOptions(
  projectId: string,
): Promise<ProductCatalogFilterOptionsResponse> {
  return apiRequest({
    method: "GET",
    path:
      "/api/v1/supply/projects/" +
      encodeURIComponent(projectId) +
      "/products/filter-options",
  });
}

export function listAvailableProjectProducts(
  projectId: string,
  filter: {
    keyword?: string;
    categoryParentName?: string;
    categoryName?: string;
    brandName?: string;
    tagName?: string;
  } = {},
): Promise<ProductCatalogItemResponse[]> {
  return apiRequest({
    method: "GET",
    path:
      "/api/v1/supply/projects/" +
      encodeURIComponent(projectId) +
      "/products/available",
    query: {
      keyword: filter.keyword,
      category_parent_name: filter.categoryParentName,
      category_name: filter.categoryName,
      brand_name: filter.brandName,
      tag_name: filter.tagName,
    },
  });
}

export function addProjectProduct(
  projectId: string,
  body: ProjectProductAddInput,
): Promise<ProjectProductResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/projects/" + encodeURIComponent(projectId) + "/products",
  });
}

export function batchAddProjectProducts(
  projectId: string,
  items: ProjectProductAddInput[],
): Promise<ProjectProductResponse[]> {
  return apiRequest({
    body: { items },
    method: "POST",
    path:
      "/api/v1/supply/projects/" +
      encodeURIComponent(projectId) +
      "/products/batch",
  });
}

export function updateProjectProductCode(
  projectId: string,
  projectProductId: string,
  body: ProjectProductCodeUpdateInput,
): Promise<ProjectProductResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path:
      "/api/v1/supply/projects/" +
      encodeURIComponent(projectId) +
      "/products/" +
      encodeURIComponent(projectProductId),
  });
}

export function removeProjectProduct(
  projectId: string,
  projectProductId: string,
): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path:
      "/api/v1/supply/projects/" +
      encodeURIComponent(projectId) +
      "/products/" +
      encodeURIComponent(projectProductId),
  });
}
