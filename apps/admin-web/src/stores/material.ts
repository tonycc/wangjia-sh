import { defineStore } from "pinia";
import { ref } from "vue";
import { getErrorMessage } from "../api/client";
import { materialRepository } from "../material/materialRepository";
import {
  type CategoryItem,
  type BrandItem,
  type ProductItem,
} from "../api/material";

export const useMaterialStore = defineStore("material", () => {
  // Categories
  const categoryTree = ref<CategoryItem[]>([]);
  const categoriesLoading = ref(false);

  // Brands
  const brands = ref<BrandItem[]>([]);
  const brandsLoading = ref(false);

  // Products
  const products = ref<ProductItem[]>([]);
  const currentProduct = ref<ProductItem | null>(null);
  const productsLoading = ref(false);
  const productDetailLoading = ref(false);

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

  async function addProduct(data: Parameters<typeof materialRepository.createProduct>[0]) {
    await materialRepository.createProduct(data);
    await loadProducts();
  }

  async function editProduct(id: string, data: Parameters<typeof materialRepository.updateProduct>[1]) {
    await materialRepository.updateProduct(id, data);
    await loadProducts();
  }

  async function removeProduct(id: string) {
    await materialRepository.deleteProduct(id);
    await loadProducts();
  }

  function clearError() { error.value = ""; }

  return {
    categoryTree, categoriesLoading,
    brands, brandsLoading,
    products, currentProduct, productsLoading, productDetailLoading,
    error,
    loadCategories, addCategory, editCategory, removeCategory,
    loadBrands, addBrand, editBrand, removeBrand,
    loadProducts, searchProducts, loadProduct, addProduct, editProduct, removeProduct,
    clearError,
  };
});
