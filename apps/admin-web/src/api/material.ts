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

// ---------------------------------------------------------------------------
// Products
// ---------------------------------------------------------------------------
export interface ProductSpecItem {
  label: string;
  value: string;
}

export interface ProductDetailSection {
  title: string;
  content: string;
}

export interface ProductItem {
  id: string;
  code: string;
  name: string;
  category_id: string;
  brand_id: string;
  description: string | null;
  status: string;
  image_url: string | null;
  detail_image_url: string | null;
  tags: string[];
  model: string | null;
  system_code: string | null;
  material_level: string | null;
  price: string | null;
  unit: string | null;
  usage_count: number | null;
  usage_rate: string | null;
  specs: ProductSpecItem[];
  detail_sections: ProductDetailSection[];
}

export interface ProductListResponse {
  products: ProductItem[];
}
