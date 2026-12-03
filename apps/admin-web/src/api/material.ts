import type { components } from "../../../../packages/api-client/src/generated/schema";
import { apiDownload, apiRequest, apiUpload } from "./client";

type CategoryResponse = components["schemas"]["CategoryResponse"];
type BrandResponse = components["schemas"]["BrandResponse"];
type TagResponse = components["schemas"]["TagResponse"];
type TagGroupResponse = components["schemas"]["TagGroupResponse"];
type ProductResponse = components["schemas"]["ProductResponse"];
type SkuResponse = components["schemas"]["SkuResponse"];
type MaterialSearchResponse = components["schemas"]["MaterialSearchResponse"];

export type CategoryCreateInput = components["schemas"]["CategoryCreate"];
export type CategoryUpdateInput = components["schemas"]["CategoryUpdate"];
export type BrandCreateInput = components["schemas"]["BrandCreate"];
export type BrandUpdateInput = components["schemas"]["BrandUpdate"];
export type TagGroupCreateInput = components["schemas"]["TagGroupCreate"];
export type TagGroupUpdateInput = components["schemas"]["TagGroupUpdate"];
export type TagCreateInput = components["schemas"]["TagCreate"];
export type TagUpdateInput = components["schemas"]["TagUpdate"];
export type ProductCreateInput = components["schemas"]["ProductCreate"];
export type ProductUpdateInput = components["schemas"]["ProductUpdate"];
export type ProductImportItemInput = components["schemas"]["ProductImportItem"];

export interface CategoryItem extends Omit<CategoryResponse, "children"> {
  parent_id: string | null;
  description: string | null;
  children: CategoryItem[];
}

export interface BrandItem extends BrandResponse {
  country: string | null;
  description: string | null;
}

export interface MaterialTagItem extends TagResponse {
  description: string | null;
}

export interface MaterialTagGroupItem extends Omit<TagGroupResponse, "tags"> {
  description: string | null;
  tags: MaterialTagItem[];
}

export interface ProductItem extends Omit<ProductResponse, "brand_id" | "tags" | "category_id" | "is_expired"> {
  category_id: string | null;
  brand_id: string | null;
  description: string | null;
  is_delivery_standard: boolean | null;
  is_centralized: boolean | null;
  remark: string | null;
  tags: MaterialTagItem[];
  product_id?: string;
  image_url?: string | null;
  model?: string | null;
  system_code?: string | null;
  unit?: string | null;
  price?: string | null;
  valid_until?: string | null;
  is_expired?: boolean;
  brand_name?: string | null;
}

export interface SkuItem extends SkuResponse {
  spec: string | null;
}

export interface CategoryTreeResponse {
  categories: CategoryItem[];
}

export interface ProductSearchParams {
  keyword?: string;
  category_id?: string;
  brand_id?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

export interface ProductListParams {
  approval_status?: ProductApprovalStatus;
  import_batch_id?: string;
  keyword?: string;
  category_id?: string;
  brand_id?: string;
  brand_party_id?: string;
  tag_id?: string;
  status?: string;
}

export interface ProductSearchResult {
  products: ProductItem[];
  total: number;
  page: number;
  page_size: number;
}

function normalizeCategory(category: CategoryResponse): CategoryItem {
  return {
    ...category,
    parent_id: category.parent_id ?? null,
    description: category.description ?? null,
    children: (category.children ?? []).map(normalizeCategory),
  };
}

function normalizeBrand(brand: BrandResponse): BrandItem {
  return {
    ...brand,
    country: brand.country ?? null,
    description: brand.description ?? null,
  };
}

function normalizeTag(tag: TagResponse): MaterialTagItem {
  return { ...tag, description: tag.description ?? null };
}

function normalizeTagGroup(group: TagGroupResponse): MaterialTagGroupItem {
  return {
    ...group,
    description: group.description ?? null,
    tags: (group.tags ?? []).map(normalizeTag),
  };
}

function normalizeProduct(product: ProductResponse): ProductItem {
  return {
    ...product,
    model: product.model ?? null,
    category_id: product.category_id ?? null,
    brand_id: product.brand_id ?? null,
    description: product.description ?? null,
    is_delivery_standard: product.is_delivery_standard ?? null,
    is_centralized: product.is_centralized ?? null,
    remark: product.remark ?? null,
    valid_until: product.valid_until ?? null,
    is_expired: Boolean(product.is_expired),
    tags: (product.tags ?? []).map(normalizeTag),
  };
}

function normalizeSku(sku: SkuResponse): SkuItem {
  return { ...sku, spec: sku.spec ?? null };
}

export async function listMaterialCategories(): Promise<CategoryTreeResponse> {
  const response = await apiRequest<components["schemas"]["CategoryTreeResponse"]>({
    method: "GET",
    path: "/api/v1/supply/materials/categories/tree",
  });
  return { categories: (response.categories ?? []).map(normalizeCategory) };
}

export function createMaterialCategory(body: CategoryCreateInput): Promise<CategoryResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/materials/categories",
  });
}

export function updateMaterialCategory(
  categoryId: string,
  body: CategoryUpdateInput,
): Promise<CategoryResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/supply/materials/categories/${encodeURIComponent(categoryId)}`,
  });
}

export function deleteMaterialCategory(categoryId: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/supply/materials/categories/${encodeURIComponent(categoryId)}`,
  });
}

export async function listMaterialBrands(
  params: { brand_party_id?: string } = {},
): Promise<{ brands: BrandItem[] }> {
  const response = await apiRequest<BrandResponse[]>({
    method: "GET",
    path: "/api/v1/supply/materials/brands",
    query: {
      brand_party_id: params.brand_party_id,
    },
  });
  return { brands: response.map(normalizeBrand) };
}

export function createMaterialBrand(body: BrandCreateInput): Promise<BrandResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/materials/brands",
  });
}

export function updateMaterialBrand(
  brandId: string,
  body: BrandUpdateInput,
): Promise<BrandResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/supply/materials/brands/${encodeURIComponent(brandId)}`,
  });
}

export function deleteMaterialBrand(brandId: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/supply/materials/brands/${encodeURIComponent(brandId)}`,
  });
}

export async function listMaterialTagGroups(): Promise<MaterialTagGroupItem[]> {
  const response = await apiRequest<TagGroupResponse[]>({
    method: "GET",
    path: "/api/v1/supply/materials/tag-groups",
  });
  return response.map(normalizeTagGroup);
}

export function createMaterialTagGroup(
  body: TagGroupCreateInput,
): Promise<TagGroupResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/materials/tag-groups",
  });
}

export function updateMaterialTagGroup(
  groupId: string,
  body: TagGroupUpdateInput,
): Promise<TagGroupResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/supply/materials/tag-groups/${encodeURIComponent(groupId)}`,
  });
}

export function deleteMaterialTagGroup(groupId: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/supply/materials/tag-groups/${encodeURIComponent(groupId)}`,
  });
}

export function createMaterialTag(body: TagCreateInput): Promise<TagResponse> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/materials/tags",
  });
}

export function updateMaterialTag(
  tagId: string,
  body: TagUpdateInput,
): Promise<TagResponse> {
  return apiRequest({
    body,
    method: "PATCH",
    path: `/api/v1/supply/materials/tags/${encodeURIComponent(tagId)}`,
  });
}

export function deleteMaterialTag(tagId: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/supply/materials/tags/${encodeURIComponent(tagId)}`,
  });
}

export async function listMaterialProducts(
  params: ProductListParams = {},
): Promise<{ products: ProductItem[] }> {
  const response = await apiRequest<ProductResponse[]>({
    method: "GET",
    path: "/api/v1/supply/materials/products",
    query: {
      keyword: params.keyword,
      category_id: params.category_id,
      brand_id: params.brand_id,
      brand_party_id: params.brand_party_id,
      tag_id: params.tag_id,
      status: params.status,
      approval_status: params.approval_status,
      import_batch_id: params.import_batch_id,
    },
  });
  return { products: response.map(normalizeProduct) };
}

export async function searchMaterials(
  params: ProductSearchParams = {},
): Promise<ProductSearchResult> {
  const response = await apiRequest<MaterialSearchResponse>({
    method: "GET",
    path: "/api/v1/supply/materials",
    query: {
      ...params,
      page: params.page === undefined ? undefined : String(params.page),
      page_size: params.page_size === undefined ? undefined : String(params.page_size),
    },
  });
  return {
    products: (response.items ?? []).map((item) => ({
      id: item.sku_id,
      product_id: item.product.id,
      code: item.code,
      name: item.name,
      category_id: item.category_path?.[item.category_path.length - 1]?.id ?? null,
      brand_id: item.brand?.id ?? null,
      brand_name: item.brand?.name ?? null,
      description: null,
      is_delivery_standard: null,
      is_centralized: null,
      remark: null,
      status: item.status,
      // 选品检索只返回已审核产品
      approval_status: "approved",
      tags: [],
      image_url: item.primary_image_url ?? null,
      model: item.spec ?? null,
      system_code: item.product.code,
      unit: item.unit,
    })),
    total: response.total,
    page: response.page,
    page_size: response.page_size,
  };
}

export async function getMaterialProduct(productId: string): Promise<ProductItem> {
  const response = await apiRequest<ProductResponse>({
    method: "GET",
    path: `/api/v1/supply/materials/products/${encodeURIComponent(productId)}`,
  });
  return normalizeProduct(response);
}

export async function uploadMaterialProductImage(productId: string, file: File): Promise<ProductItem> {
  const body = new FormData();
  body.append("file", file);
  const response = await apiUpload<ProductResponse>({
    body,
    method: "POST",
    path: `/api/v1/supply/materials/products/${encodeURIComponent(productId)}/image`,
  });
  return normalizeProduct(response);
}

export async function listMaterialSkus(productId?: string): Promise<SkuItem[]> {
  const response = await apiRequest<SkuResponse[]>({
    method: "GET",
    path: "/api/v1/supply/materials/skus",
    query: { product_id: productId },
  });
  return response.map(normalizeSku);
}

export async function getMaterialSku(skuId: string): Promise<ProductItem> {
  const response = await apiRequest<components["schemas"]["MaterialDetailResponse"]>({
    method: "GET",
    path: `/api/v1/supply/materials/${encodeURIComponent(skuId)}`,
  });
  return {
    id: response.sku_id,
    product_id: response.product.id,
    code: response.code,
    name: response.name,
    category_id: response.category_path?.[response.category_path.length - 1]?.id ?? null,
    brand_id: response.brand?.id ?? null,
    brand_name: response.brand?.name ?? null,
    description: null,
    is_delivery_standard: null,
    is_centralized: null,
    remark: null,
    status: response.status,
    // SKU 详情只返回已审核产品
    approval_status: "approved",
    tags: [],
    model: response.spec ?? null,
    system_code: response.product.code,
    unit: response.unit,
    price: null,
  };
}

export async function createMaterialProduct(body: ProductCreateInput): Promise<ProductItem> {
  const response = await apiRequest<ProductResponse>({
    body,
    method: "POST",
    path: "/api/v1/supply/materials/products",
  });
  return normalizeProduct(response);
}

export async function updateMaterialProduct(
  productId: string,
  body: ProductUpdateInput,
): Promise<ProductItem> {
  const response = await apiRequest<ProductResponse>({
    body,
    method: "PATCH",
    path: `/api/v1/supply/materials/products/${encodeURIComponent(productId)}`,
  });
  return normalizeProduct(response);
}

export function deleteMaterialProduct(productId: string): Promise<void> {
  return apiRequest({
    method: "DELETE",
    path: `/api/v1/supply/materials/products/${encodeURIComponent(productId)}`,
  });
}

// ---------------------------------------------------------------------------
// Product import (p1-ext-01)
// ---------------------------------------------------------------------------
export type ProductImportRow = components["schemas"]["ProductImportRow"];
export type ProductImportSkippedRow = components["schemas"]["ProductImportSkippedRow"];
export type ProductImportPreview =
  components["schemas"]["ProductImportPreviewResponse"];
export type ProductImportResponse = components["schemas"]["ProductImportResponse"];
export type ProductImportRowResult = components["schemas"]["ProductImportRowResult"];

export function previewProductImport(file: File): Promise<ProductImportPreview> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload<ProductImportPreview>({
    body: form,
    method: "POST",
    path: "/api/v1/supply/materials/products/import/preview",
  });
}

export function downloadProductImportTemplate(): Promise<Blob> {
  return apiDownload("/api/v1/supply/materials/products/import/template");
}

export function importMaterialProducts(
  items: ProductImportItemInput[],
  sourceFilename?: string | null,
): Promise<ProductImportResponse> {
  return apiRequest({
    body: { items, source_filename: sourceFilename || null },
    method: "POST",
    path: "/api/v1/supply/materials/products/import",
  });
}

export type ProductBatchCategoryResponse =
  components["schemas"]["ProductBatchCategoryResponse"];
export type ProductBatchCategoryRowResult =
  components["schemas"]["ProductBatchCategoryRowResult"];

export function batchUpdateProductCategory(
  productIds: string[],
  categoryId: string,
): Promise<ProductBatchCategoryResponse> {
  return apiRequest({
    body: { product_ids: productIds, category_id: categoryId },
    method: "POST",
    path: "/api/v1/supply/materials/products/batch-category",
  });
}

// ---------------------------------------------------------------------------
// Product batch images (p1-ext-02)
// ---------------------------------------------------------------------------
export type ProductBatchImageItem =
  components["schemas"]["ProductBatchImageItem"];
export type ProductBatchImagesUnmatched =
  components["schemas"]["ProductBatchImagesUnmatched"];
export type ProductBatchImagesResponse =
  components["schemas"]["ProductBatchImagesResponse"];

export function batchUploadProductImages(
  file: File,
): Promise<ProductBatchImagesResponse> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload<ProductBatchImagesResponse>({
    body: form,
    method: "POST",
    path: "/api/v1/supply/materials/products/batch-images",
  });
}

// ---------------------------------------------------------------------------
// 导入批次与提审批次（产品上架审批）
// ---------------------------------------------------------------------------
export type ProductApprovalStatus = ProductResponse["approval_status"];
export type ImportBatchItem = components["schemas"]["ImportBatchResponse"];
export type ApprovalBatchItem = components["schemas"]["ApprovalBatchResponse"];
export type ApprovalBatchListResponse = components["schemas"]["ApprovalBatchListResponse"];
export type SubmitApprovalBatchInput = components["schemas"]["SubmitApprovalBatchRequest"];
export type ApprovalBatchStatus = ApprovalBatchItem["status"];

export function listImportBatches(
  params: { has_drafts?: boolean; limit?: number } = {},
): Promise<ImportBatchItem[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/materials/import-batches",
    query: {
      has_drafts: params.has_drafts === undefined ? undefined : String(params.has_drafts),
      limit: params.limit ? String(params.limit) : undefined,
    },
  });
}

export interface ApprovalBatchListParams {
  status?: ApprovalBatchStatus;
  source_kind?: ApprovalBatchItem["source_kind"] | "";
  keyword?: string;
  page?: number;
  page_size?: number;
}

export function listApprovalBatches(
  params: ApprovalBatchListParams = {},
): Promise<ApprovalBatchListResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/supply/materials/approval-batches",
    query: {
      status: params.status,
      source_kind: params.source_kind || undefined,
      keyword: params.keyword || undefined,
      page: params.page ? String(params.page) : undefined,
      page_size: params.page_size ? String(params.page_size) : undefined,
    },
  });
}

export function submitApprovalBatch(body: SubmitApprovalBatchInput): Promise<ApprovalBatchItem> {
  return apiRequest({
    body,
    method: "POST",
    path: "/api/v1/supply/materials/approval-batches/submit",
  });
}
