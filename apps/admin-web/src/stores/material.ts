import { defineStore } from "pinia";
import { ref, watch } from "vue";
import { getErrorMessage } from "../api/client";
import { materialRepository } from "../material/materialRepository";
import {
  type CategoryItem,
  type BrandItem,
  type MaterialTagGroupItem,
  type ImportBatchItem,
  type ProductItem,
  type SubmitApprovalBatchInput,
} from "../api/material";

/** 产品管理页签：已上架 / 草稿 / 待审核 / 已驳回 / 已下架 */
export type ProductListTab = "active" | "draft" | "pending" | "rejected" | "discontinued";

function readStoredViewMode(key: string): "table" | "grid" {
  try {
    return globalThis.localStorage?.getItem(key) === "grid" ? "grid" : "table";
  } catch {
    return "table";
  }
}

export const useMaterialStore = defineStore("material", () => {
  // Categories
  const categoryTree = ref<CategoryItem[]>([]);
  const categoriesLoading = ref(false);

  // Brands
  const brands = ref<BrandItem[]>([]);
  const brandsLoading = ref(false);

  // Tags
  const tagGroups = ref<MaterialTagGroupItem[]>([]);
  const tagsLoading = ref(false);

  // Products
  const products = ref<ProductItem[]>([]);
  const currentProduct = ref<ProductItem | null>(null);
  const productsLoading = ref(false);
  const productDetailLoading = ref(false);

  // 产品管理列表筛选/分页状态(进入详情页返回后保留)
  const productListKeyword = ref("");
  const productListPrimaryCategoryId = ref("");
  const productListSecondaryCategoryId = ref("");
  const productListBrandId = ref("");
  const productListTagId = ref("");
  const productListStatusFilter = ref("");
  const productListTab = ref<ProductListTab>("active");
  const productListImportBatchId = ref("");

  // 含待提审草稿的导入批次（草稿页签快捷条）
  const importBatches = ref<ImportBatchItem[]>([]);
  const importBatchesLoading = ref(false);
  const productListCurrentPage = ref(1);
  const productListPageSize = ref(20);
  // 产品列表视图：table=列表视图，grid=图片视图；记住用户上次的选择
  const PRODUCT_LIST_VIEW_MODE_KEY = "material.productListViewMode";
  const productListViewMode = ref<"table" | "grid">(
    readStoredViewMode(PRODUCT_LIST_VIEW_MODE_KEY),
  );
  watch(productListViewMode, (mode) => {
    try {
      globalThis.localStorage?.setItem(PRODUCT_LIST_VIEW_MODE_KEY, mode);
    } catch {
      // localStorage 不可用时仅在内存中保留
    }
  });

  const error = ref("");

  // ---- Categories ----
  async function loadCategories() {
    categoriesLoading.value = true;
    try {
      const resp = await materialRepository.listCategories();
      categoryTree.value = resp.categories;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      categoriesLoading.value = false;
    }
  }

  async function addCategory(data: Parameters<typeof materialRepository.createCategory>[0]) {
    await materialRepository.createCategory(data);
    await loadCategories();
  }

  async function editCategory(id: string, data: Parameters<typeof materialRepository.updateCategory>[1]) {
    await materialRepository.updateCategory(id, data);
    await loadCategories();
  }

  async function removeCategory(id: string) {
    await materialRepository.deleteCategory(id);
    await loadCategories();
  }

  // ---- Brands ----
  async function loadBrands() {
    brandsLoading.value = true;
    try {
      const resp = await materialRepository.listBrands();
      brands.value = resp.brands;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      brandsLoading.value = false;
    }
  }

  async function addBrand(data: Parameters<typeof materialRepository.createBrand>[0]) {
    await materialRepository.createBrand(data);
    await loadBrands();
  }

  async function editBrand(id: string, data: Parameters<typeof materialRepository.updateBrand>[1]) {
    await materialRepository.updateBrand(id, data);
    await loadBrands();
  }

  async function removeBrand(id: string) {
    await materialRepository.deleteBrand(id);
    await loadBrands();
  }

  // ---- Tags ----
  async function loadTagGroups() {
    tagsLoading.value = true;
    try {
      tagGroups.value = await materialRepository.listTagGroups();
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      tagsLoading.value = false;
    }
  }

  async function addTagGroup(
    data: Parameters<typeof materialRepository.createTagGroup>[0],
  ) {
    await materialRepository.createTagGroup(data);
    await loadTagGroups();
  }

  async function editTagGroup(
    id: string,
    data: Parameters<typeof materialRepository.updateTagGroup>[1],
  ) {
    await materialRepository.updateTagGroup(id, data);
    await loadTagGroups();
  }

  async function removeTagGroup(id: string) {
    await materialRepository.deleteTagGroup(id);
    await loadTagGroups();
  }

  async function addTag(data: Parameters<typeof materialRepository.createTag>[0]) {
    await materialRepository.createTag(data);
    await loadTagGroups();
  }

  async function editTag(
    id: string,
    data: Parameters<typeof materialRepository.updateTag>[1],
  ) {
    await materialRepository.updateTag(id, data);
    await loadTagGroups();
  }

  async function removeTag(id: string) {
    await materialRepository.deleteTag(id);
    await loadTagGroups();
  }

  // ---- Products ----
  async function loadProducts(params?: Parameters<typeof materialRepository.listProducts>[0]) {
    productsLoading.value = true;
    try {
      const resp = await materialRepository.listProducts(params);
      products.value = resp.products;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      productsLoading.value = false;
    }
  }

  async function searchProducts(params: Parameters<typeof materialRepository.searchProducts>[0]) {
    return materialRepository.searchProducts(params);
  }

  async function loadProduct(id: string) {
    productDetailLoading.value = true;
    error.value = "";
    try {
      currentProduct.value = await materialRepository.getProduct(id);
    } catch (err) {
      currentProduct.value = null;
      error.value = getErrorMessage(err);
    } finally {
      productDetailLoading.value = false;
    }
  }

  async function uploadProductImage(id: string, file: File) {
    const updated = await materialRepository.uploadProductImage(id, file);
    if (currentProduct.value?.id === id) currentProduct.value = updated;
    products.value = products.value.map((item) => item.id === id ? { ...item, ...updated } : item);
    return updated;
  }

  async function listProductSkus(productId: string) {
    return materialRepository.listSkus(productId);
  }

  async function addProduct(data: Parameters<typeof materialRepository.createProduct>[0]) {
    await materialRepository.createProduct(data);
    await loadProducts();
  }

  async function editProduct(id: string, data: Parameters<typeof materialRepository.updateProduct>[1]) {
    await materialRepository.updateProduct(id, data);
    await loadProducts();
  }

  async function updateProductInline(id: string, data: Parameters<typeof materialRepository.updateProduct>[1]) {
    const updated = await materialRepository.updateProduct(id, data);
    if (currentProduct.value?.id === id) currentProduct.value = updated;
    products.value = products.value.map((item) => (item.id === id ? updated : item));
    return updated;
  }

  async function removeProduct(id: string) {
    await materialRepository.deleteProduct(id);
    await Promise.all([loadProducts(), loadImportBatches()]);
  }

  // ---- Product import ----
  async function downloadImportTemplate() {
    return materialRepository.downloadTemplate();
  }

  async function previewImport(file: File) {
    return materialRepository.previewProductImport(file);
  }

  async function importProducts(
    items: Parameters<typeof materialRepository.importProducts>[0],
    sourceFilename?: string | null,
  ) {
    const result = await materialRepository.importProducts(items, sourceFilename);
    if (result.created > 0) {
      await loadProducts();
      await loadBrands();
      await loadImportBatches();
    }
    return result;
  }

  // ---- Approval batches ----
  async function loadImportBatches() {
    importBatchesLoading.value = true;
    try {
      const batches = await materialRepository.listImportBatches({ has_drafts: true });
      importBatches.value = batches;
      if (
        productListImportBatchId.value
        && !batches.some((batch) => batch.id === productListImportBatchId.value)
      ) {
        productListImportBatchId.value = "";
      }
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      importBatchesLoading.value = false;
    }
  }

  async function submitApprovalBatch(body: SubmitApprovalBatchInput) {
    const batch = await materialRepository.submitApprovalBatch(body);
    await Promise.all([loadProducts(), loadImportBatches()]);
    return batch;
  }

  async function batchUpdateCategory(productIds: string[], categoryId: string) {
    const result = await materialRepository.batchUpdateCategory(productIds, categoryId);
    if (result.updated > 0) {
      await loadProducts();
    }
    return result;
  }

  async function batchUploadProductImages(file: File) {
    const result = await materialRepository.batchUploadProductImages(file);
    if (result.matched_count > 0) {
      await loadProducts();
    }
    return result;
  }

  function clearError() { error.value = ""; }

  return {
    categoryTree, categoriesLoading,
    brands, brandsLoading,
    tagGroups, tagsLoading,
    products, currentProduct, productsLoading, productDetailLoading,
    productListKeyword, productListPrimaryCategoryId, productListSecondaryCategoryId,
    productListBrandId, productListTagId, productListStatusFilter,
    productListTab, productListImportBatchId,
    importBatches, importBatchesLoading,
    productListCurrentPage, productListPageSize, productListViewMode,
    error,
    loadCategories, addCategory, editCategory, removeCategory,
    loadBrands, addBrand, editBrand, removeBrand,
    loadTagGroups, addTagGroup, editTagGroup, removeTagGroup,
    addTag, editTag, removeTag,
    loadProducts, searchProducts, loadProduct, listProductSkus,
    addProduct, editProduct, updateProductInline, removeProduct, uploadProductImage,
    downloadImportTemplate,
    previewImport, importProducts, batchUpdateCategory, batchUploadProductImages,
    loadImportBatches, submitApprovalBatch,
    clearError,
  };
});
