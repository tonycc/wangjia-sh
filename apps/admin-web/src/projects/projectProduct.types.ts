export interface ProductCatalogItem {
  id: string;
  code: string;
  name: string;
  categoryParentName: string;
  categoryName: string;
  brandName: string;
  tagNames: string[];
}

export interface ProjectProduct {
  id: string;
  projectId: string;
  productId: string;
  catalogCode: string;
  productName: string;
  categoryName: string;
  brandName: string;
  tagNames: string[];
  projectProductCode: string;
  addedAt: string;
}

export interface ProductCatalogFilter {
  keyword?: string;
  categoryParentName?: string;
  categoryName?: string;
  brandName?: string;
  tagName?: string;
}

export interface ProductCategoryGroup {
  name: string;
  children: string[];
}

export interface ProductCatalogFilterOptions {
  categories: string[];
  categoryGroups: ProductCategoryGroup[];
  brands: string[];
  tags: string[];
}

export interface AddProjectProductInput {
  productId: string;
  projectProductCode?: string;
}

export interface ProjectProductRepository {
  list(projectId: string, search?: string): Promise<ProjectProduct[]>;
  listFilterOptions(projectId: string): Promise<ProductCatalogFilterOptions>;
  listAvailableProducts(projectId: string, filter?: ProductCatalogFilter): Promise<ProductCatalogItem[]>;
  add(projectId: string, input: AddProjectProductInput): Promise<ProjectProduct>;
  addMany(projectId: string, inputs: AddProjectProductInput[]): Promise<ProjectProduct[]>;
  updateCode(
    projectId: string,
    id: string,
    projectProductCode: string,
  ): Promise<ProjectProduct>;
  remove(projectId: string, id: string): Promise<void>;
}
