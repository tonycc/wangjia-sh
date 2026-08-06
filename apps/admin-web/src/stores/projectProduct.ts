import { defineStore } from "pinia";
import { ref } from "vue";
import { projectProductRepository } from "../projects/projectProductRepository";
import type {
  AddProjectProductInput,
  ProductCatalogFilter,
  ProductCatalogFilterOptions,
  ProductCatalogItem,
  ProjectProduct,
} from "../projects/projectProduct.types";

export const useProjectProductStore = defineStore("projectProduct", () => {
  const products = ref<ProjectProduct[]>([]);
  const availableProducts = ref<ProductCatalogItem[]>([]);
  const filterOptions = ref<ProductCatalogFilterOptions>({
    categories: [],
    categoryGroups: [],
    brands: [],
    tags: [],
  });
  const productsLoading = ref(false);
  const availableProductsLoading = ref(false);
  const error = ref("");

  async function loadProducts(projectId: string, search = "") {
    productsLoading.value = true;
    error.value = "";
    try {
      products.value = await projectProductRepository.list(projectId, search);
    } catch (err) {
      error.value = err instanceof Error ? err.message : "加载项目产品失败";
    } finally {
      productsLoading.value = false;
    }
  }

  async function loadFilterOptions(projectId: string) {
    try {
      filterOptions.value = await projectProductRepository.listFilterOptions(projectId);
    } catch (err) {
      error.value = err instanceof Error ? err.message : "加载产品筛选项失败";
    }
  }

  async function loadAvailableProducts(projectId: string, filter: ProductCatalogFilter = {}) {
    availableProductsLoading.value = true;
    error.value = "";
    try {
      availableProducts.value = await projectProductRepository.listAvailableProducts(projectId, filter);
    } catch (err) {
      error.value = err instanceof Error ? err.message : "加载可选产品失败";
    } finally {
      availableProductsLoading.value = false;
    }
  }

  async function addProduct(projectId: string, input: AddProjectProductInput) {
    const product = await projectProductRepository.add(projectId, input);
    await Promise.all([loadProducts(projectId), loadAvailableProducts(projectId)]);
    return product;
  }

  async function addProducts(projectId: string, inputs: AddProjectProductInput[]) {
    const products = await projectProductRepository.addMany(projectId, inputs);
    await Promise.all([loadProducts(projectId), loadAvailableProducts(projectId)]);
    return products;
  }

  async function updateProductCode(projectId: string, id: string, projectProductCode: string) {
    const product = await projectProductRepository.updateCode(projectId, id, projectProductCode);
    await loadProducts(projectId);
    return product;
  }

  async function removeProduct(projectId: string, id: string) {
    await projectProductRepository.remove(projectId, id);
    await Promise.all([loadProducts(projectId), loadAvailableProducts(projectId)]);
  }

  function clearError() {
    error.value = "";
  }

  return {
    products,
    availableProducts,
    filterOptions,
    productsLoading,
    availableProductsLoading,
    error,
    loadProducts,
    loadFilterOptions,
    loadAvailableProducts,
    addProduct,
    addProducts,
    updateProductCode,
    removeProduct,
    clearError,
  };
});
