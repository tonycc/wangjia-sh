import {
  addProjectProduct,
  batchAddProjectProducts,
  listAvailableProjectProducts,
  listProjectProductFilterOptions,
  listProjectProducts,
  removeProjectProduct,
  updateProjectProductCode,
} from "../api/projects";
import type {
  AddProjectProductInput,
  ProductCatalogFilter,
  ProductCatalogFilterOptions,
  ProductCatalogItem,
  ProjectProduct,
  ProjectProductRepository,
} from "./projectProduct.types";

function normalizeProjectProduct(
  response: Awaited<ReturnType<typeof listProjectProducts>>[number],
): ProjectProduct {
  return {
    id: response.id,
    projectId: response.project_id,
    productId: response.product_id,
    catalogCode: response.catalog_code,
    productName: response.product_name,
    categoryName: response.category_name,
    brandName: response.brand_name ?? "",
    tagNames: response.tag_names ?? [],
    projectProductCode: response.project_product_code ?? "",
    addedAt: response.added_at,
  };
}

function normalizeCatalogProduct(
  response: Awaited<ReturnType<typeof listAvailableProjectProducts>>[number],
): ProductCatalogItem {
  return {
    id: response.id,
    code: response.code,
    name: response.name,
    categoryParentName: response.category_parent_name ?? "",
    categoryName: response.category_name,
    brandName: response.brand_name ?? "",
    tagNames: response.tag_names ?? [],
  };
}

function toAddInput(input: AddProjectProductInput) {
  return {
    product_id: input.productId,
    project_product_code: input.projectProductCode ?? "",
  };
}

export const apiProjectProductRepository: ProjectProductRepository = {
  async list(projectId, search = "") {
    const response = await listProjectProducts(projectId, search || undefined);
    return response.map(normalizeProjectProduct);
  },

  async listFilterOptions(projectId: string): Promise<ProductCatalogFilterOptions> {
    const response = await listProjectProductFilterOptions(projectId);
    return {
      categories: response.categories ?? [],
      categoryGroups: (response.category_groups ?? []).map((group) => ({
        name: group.name,
        children: group.children ?? [],
      })),
      brands: response.brands ?? [],
      tags: response.tags ?? [],
    };
  },

  async listAvailableProducts(projectId: string, filter: ProductCatalogFilter = {}) {
    const response = await listAvailableProjectProducts(projectId, filter);
    return response.map(normalizeCatalogProduct);
  },

  async add(projectId, input) {
    return normalizeProjectProduct(await addProjectProduct(projectId, toAddInput(input)));
  },

  async addMany(projectId, inputs) {
    const response = await batchAddProjectProducts(projectId, inputs.map(toAddInput));
    return response.map(normalizeProjectProduct);
  },

  async updateCode(projectId: string, projectProductId: string, projectProductCode: string) {
    return normalizeProjectProduct(
      await updateProjectProductCode(projectId, projectProductId, {
        project_product_code: projectProductCode,
      }),
    );
  },

  async remove(projectId, projectProductId) {
    await removeProjectProduct(projectId, projectProductId);
  },
};
