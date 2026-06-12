import { apiRequest } from "./client";

// ---------------------------------------------------------------------------
// Material Search
// ---------------------------------------------------------------------------
export interface MaterialSearchParams {
  keyword?: string;
  category_id?: string;
  brand_id?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

export interface CategoryPathItem {
  id: string;
  name: string;
}

export interface MaterialSearchItem {
  sku_id: string;
  code: string;
  name: string;
  product: { id: string; name: string; code: string };
  brand: { id: string; name: string };
  category_path: CategoryPathItem[];
  spec: string | null;
  unit: string;
  primary_image_url: string | null;
  status: string;
}

export interface MaterialSearchResponse {
  total: number;
  page: number;
  page_size: number;
  items: MaterialSearchItem[];
}

export function searchMaterials(
  params: MaterialSearchParams = {},
): Promise<MaterialSearchResponse> {
  const query: Record<string, string | undefined> = {
    keyword: params.keyword || undefined,
    category_id: params.category_id || undefined,
    brand_id: params.brand_id || undefined,
    status: params.status || undefined,
    page: params.page?.toString() || undefined,
    page_size: params.page_size?.toString() || undefined,
  };
  return apiRequest<MaterialSearchResponse>({
    method: "GET", path: "/api/v1/supply/materials", query,
  });
}

export interface MaterialDetailResponse {
  sku_id: string;
  code: string;
  name: string;
  spec: string | null;
  unit: string;
  status: string;
  product: { id: string; name: string; code: string; status: string };
  brand: { id: string; name: string; code: string };
  category_path: CategoryPathItem[];
}

export function getMaterialDetail(skuId: string): Promise<MaterialDetailResponse> {
  return apiRequest<MaterialDetailResponse>({
    method: "GET",
    path: `/api/v1/supply/materials/${encodeURIComponent(skuId)}`,
  });
}

// ---------------------------------------------------------------------------
// Categories
// ---------------------------------------------------------------------------
export interface CategoryItem {
  id: string;
  code: string;
  name: string;
  parent_id: string | null;
  sort_order: number;
  description: string | null;
  children: CategoryItem[];
}

export interface CategoryTreeResponse {
  categories: CategoryItem[];
}

export function listCategories(): Promise<CategoryTreeResponse> {
  return apiRequest<CategoryTreeResponse>({
    method: "GET", path: "/api/v1/supply/materials/categories/tree",
  });
}

export function createCategory(body: {
  code: string; name: string; parent_id?: string; sort_order?: number; description?: string;
}): Promise<CategoryItem> {
  return apiRequest<CategoryItem>({
    body, method: "POST", path: "/api/v1/supply/materials/categories",
  });
}

export function updateCategory(
  id: string, body: { name?: string; sort_order?: number; description?: string },
): Promise<CategoryItem> {
  return apiRequest<CategoryItem>({
    body, method: "PATCH",
    path: `/api/v1/supply/materials/categories/${encodeURIComponent(id)}`,
  });
}

export function deleteCategory(id: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/supply/materials/categories/${encodeURIComponent(id)}`,
  });
}

// ---------------------------------------------------------------------------
// Brands
// ---------------------------------------------------------------------------
export interface BrandItem {
  id: string;
  code: string;
  name: string;
  country: string | null;
  status: string;
}

export interface BrandListResponse {
  brands: BrandItem[];
}

export function listBrands(): Promise<BrandListResponse> {
  return apiRequest<BrandListResponse>({
    method: "GET", path: "/api/v1/supply/materials/brands",
  });
}

export function createBrand(body: {
  code: string; name: string; country?: string; description?: string;
}): Promise<BrandItem> {
  return apiRequest<BrandItem>({
    body, method: "POST", path: "/api/v1/supply/materials/brands",
  });
}

export function updateBrand(
  id: string, body: { name?: string; country?: string; description?: string },
): Promise<BrandItem> {
  return apiRequest<BrandItem>({
    body, method: "PATCH",
    path: `/api/v1/supply/materials/brands/${encodeURIComponent(id)}`,
  });
}

export function deleteBrand(id: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/supply/materials/brands/${encodeURIComponent(id)}`,
  });
}

// ---------------------------------------------------------------------------
// Products
// ---------------------------------------------------------------------------
export interface ProductItem {
  id: string;
  code: string;
  name: string;
  category_id: string;
  brand_id: string;
  description: string | null;
  status: string;
}

export interface ProductListResponse {
  products: ProductItem[];
}

export function listProducts(
  params?: { category_id?: string; brand_id?: string; status?: string },
): Promise<ProductListResponse> {
  return apiRequest<ProductListResponse>({
    method: "GET", path: "/api/v1/supply/materials/products", query: params as Record<string, string | undefined>,
  });
}

export function createProduct(body: {
  code: string; name: string; category_id: string; brand_id: string; description?: string;
}): Promise<ProductItem> {
  return apiRequest<ProductItem>({
    body, method: "POST", path: "/api/v1/supply/materials/products",
  });
}

export function updateProduct(
  id: string, body: { name?: string; status?: string; description?: string },
): Promise<ProductItem> {
  return apiRequest<ProductItem>({
    body, method: "PATCH",
    path: `/api/v1/supply/materials/products/${encodeURIComponent(id)}`,
  });
}

export function deleteProduct(id: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/supply/materials/products/${encodeURIComponent(id)}`,
  });
}

// ---------------------------------------------------------------------------
// SKUs
// ---------------------------------------------------------------------------
export interface SkuItem {
  id: string;
  code: string;
  name: string;
  product_id: string;
  spec: string | null;
  unit: string;
  status: string;
}

export interface SkuListResponse {
  skus: SkuItem[];
}

export function listSkus(
  params?: { product_id?: string; status?: string },
): Promise<SkuListResponse> {
  return apiRequest<SkuListResponse>({
    method: "GET", path: "/api/v1/supply/materials/skus", query: params as Record<string, string | undefined>,
  });
}

export function createSku(body: {
  code: string; name: string; product_id: string; spec?: string; unit: string;
}): Promise<SkuItem> {
  return apiRequest<SkuItem>({
    body, method: "POST", path: "/api/v1/supply/materials/skus",
  });
}

export function updateSku(
  id: string, body: { name?: string; status?: string; spec?: string; unit?: string },
): Promise<SkuItem> {
  return apiRequest<SkuItem>({
    body, method: "PATCH",
    path: `/api/v1/supply/materials/skus/${encodeURIComponent(id)}`,
  });
}

export function deleteSku(id: string): Promise<void> {
  return apiRequest<void>({
    method: "DELETE",
    path: `/api/v1/supply/materials/skus/${encodeURIComponent(id)}`,
  });
}
