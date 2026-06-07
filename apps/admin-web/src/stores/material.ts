import { defineStore } from "pinia";
import { ref } from "vue";
import { getErrorMessage } from "../api/client";
import {
  searchMaterials,
  getMaterialDetail,
  listCategories,
  createCategory,
  updateCategory,
  deleteCategory,
  listBrands,
  createBrand,
  updateBrand,
  deleteBrand,
  listProducts,
  createProduct,
  updateProduct,
  deleteProduct,
  listSkus,
  createSku,
  updateSku,
  deleteSku,
  listPriceLists,
  createPriceList,
  updatePriceList,
  publishPriceList,
  archivePriceList,
  type MaterialSearchItem,
  type MaterialSearchParams,
  type MaterialDetailResponse,
  type CategoryItem,
  type BrandItem,
  type ProductItem,
  type SkuItem,
  type PriceList,
} from "../api/material";

export const useMaterialStore = defineStore("material", () => {
  // Search
  const searchResults = ref<MaterialSearchItem[]>([]);
  const searchTotal = ref(0);
  const searchLoading = ref(false);

  // Detail
  const currentSku = ref<MaterialDetailResponse | null>(null);
  const detailLoading = ref(false);

  // Categories
  const categoryTree = ref<CategoryItem[]>([]);
  const categoriesLoading = ref(false);

  // Brands
  const brands = ref<BrandItem[]>([]);
  const brandsLoading = ref(false);

  // Products
  const products = ref<ProductItem[]>([]);
  const productsLoading = ref(false);

  // SKUs
  const skus = ref<SkuItem[]>([]);
  const skusLoading = ref(false);

  // Price Lists
  const priceLists = ref<PriceList[]>([]);
  const priceListsLoading = ref(false);

  const error = ref("");

  // ---- Search ----
  async function search(params: MaterialSearchParams = {}) {
    searchLoading.value = true;
    error.value = "";
    try {
      const resp = await searchMaterials(params);
      searchResults.value = resp.items;
      searchTotal.value = resp.total;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      searchLoading.value = false;
    }
  }

  // ---- Detail ----
  async function loadDetail(skuId: string) {
    detailLoading.value = true;
    error.value = "";
    try {
      currentSku.value = await getMaterialDetail(skuId);
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      detailLoading.value = false;
    }
  }

  // ---- Categories ----
  async function loadCategories() {
    categoriesLoading.value = true;
    try {
      const resp = await listCategories();
      categoryTree.value = resp.categories;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      categoriesLoading.value = false;
    }
  }

  async function addCategory(data: Parameters<typeof createCategory>[0]) {
    await createCategory(data);
    await loadCategories();
  }

  async function editCategory(id: string, data: Parameters<typeof updateCategory>[1]) {
    await updateCategory(id, data);
    await loadCategories();
  }

  async function removeCategory(id: string) {
    await deleteCategory(id);
    await loadCategories();
  }

  // ---- Brands ----
  async function loadBrands() {
    brandsLoading.value = true;
    try {
      const resp = await listBrands();
      brands.value = resp.brands;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      brandsLoading.value = false;
    }
  }

  async function addBrand(data: Parameters<typeof createBrand>[0]) {
    await createBrand(data);
    await loadBrands();
  }

  async function editBrand(id: string, data: Parameters<typeof updateBrand>[1]) {
    await updateBrand(id, data);
    await loadBrands();
  }

  async function removeBrand(id: string) {
    await deleteBrand(id);
    await loadBrands();
  }

  // ---- Products ----
  async function loadProducts(params?: Parameters<typeof listProducts>[0]) {
    productsLoading.value = true;
    try {
      const resp = await listProducts(params);
      products.value = resp.products;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      productsLoading.value = false;
    }
  }

  async function addProduct(data: Parameters<typeof createProduct>[0]) {
    await createProduct(data);
    await loadProducts();
  }

  async function editProduct(id: string, data: Parameters<typeof updateProduct>[1]) {
    await updateProduct(id, data);
    await loadProducts();
  }

  async function removeProduct(id: string) {
    await deleteProduct(id);
    await loadProducts();
  }

  // ---- SKUs ----
  async function loadSkus(params?: Parameters<typeof listSkus>[0]) {
    skusLoading.value = true;
    try {
      const resp = await listSkus(params);
      skus.value = resp.skus;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      skusLoading.value = false;
    }
  }

  async function addSku(data: Parameters<typeof createSku>[0]) {
    await createSku(data);
    await loadSkus();
  }

  async function editSku(id: string, data: Parameters<typeof updateSku>[1]) {
    await updateSku(id, data);
    await loadSkus();
  }

  async function removeSku(id: string) {
    await deleteSku(id);
    await loadSkus();
  }

  // ---- Price Lists ----
  async function loadPriceLists(params?: Parameters<typeof listPriceLists>[0]) {
    priceListsLoading.value = true;
    try {
      const resp = await listPriceLists(params);
      priceLists.value = resp.price_lists;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      priceListsLoading.value = false;
    }
  }

  async function addPriceList(data: Parameters<typeof createPriceList>[0]) {
    await createPriceList(data);
    await loadPriceLists();
  }

  async function editPriceList(id: string, data: Parameters<typeof updatePriceList>[1]) {
    await updatePriceList(id, data);
    await loadPriceLists();
  }

  async function publishPrice(id: string) {
    await publishPriceList(id);
    await loadPriceLists();
  }

  async function archivePrice(id: string) {
    await archivePriceList(id);
    await loadPriceLists();
  }

  function clearError() { error.value = ""; }

  return {
    searchResults, searchTotal, searchLoading,
    currentSku, detailLoading,
    categoryTree, categoriesLoading,
    brands, brandsLoading,
    products, productsLoading,
    skus, skusLoading,
    priceLists, priceListsLoading,
    error,
    search, loadDetail,
    loadCategories, addCategory, editCategory, removeCategory,
    loadBrands, addBrand, editBrand, removeBrand,
    loadProducts, addProduct, editProduct, removeProduct,
    loadSkus, addSku, editSku, removeSku,
    loadPriceLists, addPriceList, editPriceList, publishPrice, archivePrice,
    clearError,
  };
});
