<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { CategoryItem, ProductItem } from "../../api/material";
import { useMaterialStore } from "../../stores/material";

const emit = defineEmits<{
  select: [product: ProductItem];
}>();

const materialStore = useMaterialStore();

const keyword = ref("");
const categoryId = ref("");
const brandId = ref("");
const page = ref(1);
const pageSize = ref(8);

const products = ref<ProductItem[]>([]);
const total = ref(0);
const loading = ref(false);
let keywordTimer: ReturnType<typeof setTimeout> | null = null;

const flatCategories = computed(() => {
  const result: { id: string; label: string }[] = [];
  function walk(items: CategoryItem[], depth: number) {
    for (const item of items) {
      result.push({ id: item.id, label: `${"\u3000".repeat(depth)}${item.name}` });
      if (item.children?.length) walk(item.children, depth + 1);
    }
  }
  walk(materialStore.categoryTree, 0);
  return result;
});

async function runSearch() {
  loading.value = true;
  try {
    const resp = await materialStore.searchProducts({
      keyword: keyword.value || undefined,
      category_id: categoryId.value || undefined,
      brand_id: brandId.value || undefined,
      status: "active",
      page: page.value,
      page_size: pageSize.value,
    });
    products.value = resp.products;
    total.value = resp.total;
  } finally {
    loading.value = false;
  }
}

function onKeywordInput() {
  if (keywordTimer) clearTimeout(keywordTimer);
  keywordTimer = setTimeout(() => {
    page.value = 1;
    void runSearch();
  }, 300);
}

function onFilterChange() {
  page.value = 1;
  void runSearch();
}

function onPageChange(next: number) {
  page.value = next;
  void runSearch();
}

function productLabel(product: ProductItem): string {
  const suffix = product.model || product.system_code || product.code;
  return `${product.name} · ${suffix}`;
}

function choose(product: ProductItem) {
  emit("select", product);
}

onMounted(async () => {
  if (!materialStore.categoryTree.length) await materialStore.loadCategories();
  if (!materialStore.brands.length) await materialStore.loadBrands();
  await runSearch();
});
</script>

<template>
  <div class="product-picker">
    <div class="picker-filters">
      <el-input
        v-model="keyword"
        class="picker-input"
        placeholder="搜索物料名称、编码、型号"
        size="small"
        clearable
        @input="onKeywordInput"
      />
      <el-select
        v-model="categoryId"
        class="picker-select"
        placeholder="类目"
        size="small"
        clearable
        :teleported="false"
        @update:model-value="onFilterChange"
      >
        <el-option v-for="item in flatCategories" :key="item.id" :label="item.label" :value="item.id" />
      </el-select>
      <el-select
        v-model="brandId"
        class="picker-select"
        placeholder="品牌"
        size="small"
        clearable
        :teleported="false"
        @update:model-value="onFilterChange"
      >
        <el-option v-for="brand in materialStore.brands" :key="brand.id" :label="brand.name" :value="brand.id" />
      </el-select>
    </div>
    <div v-loading="loading" class="picker-list">
      <div v-if="!loading && !products.length" class="picker-empty">未找到匹配的物料</div>
      <button
        v-for="product in products"
        :key="product.id"
        type="button"
        class="picker-item"
        data-action="select"
        @click="choose(product)"
      >
        <img v-if="product.image_url" :src="product.image_url" :alt="product.name" class="picker-thumb" />
        <span class="picker-name">{{ productLabel(product) }}</span>
      </button>
    </div>
    <div class="picker-footer">
      <el-pagination
        background
        layout="prev, pager, next"
        :page-size="pageSize"
        :total="total"
        :current-page="page"
        pager-count="5"
        @current-change="onPageChange"
      />
    </div>
  </div>
</template>

<style scoped>
.product-picker {
  width: 360px;
  max-width: 90vw;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: var(--font-size-body, 13px);
  color: var(--color-text-primary, #111827);
}

.product-picker .el-input,
.product-picker .el-select,
.product-picker .el-select .el-input__inner,
.product-picker .el-input__inner {
  font-size: var(--font-size-body, 13px);
}

.product-picker .el-select-dropdown {
  z-index: 3000;
}

.picker-filters {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.picker-input {
  grid-column: 1 / -1;
}

.picker-select {
  width: 100%;
}

.picker-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 320px;
  overflow-y: auto;
  min-height: 80px;
}

.picker-empty {
  padding: 20px 8px;
  text-align: center;
  color: var(--color-text-muted, #6b7280);
  font-size: var(--font-size-caption, 12px);
}

.picker-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  text-align: left;
  cursor: pointer;
  font: inherit;
  color: inherit;
}

.picker-item:hover {
  border-color: var(--color-border, #e5e7eb);
  background: var(--color-page, #f9fafb);
}

.picker-thumb {
  width: 32px;
  height: 32px;
  object-fit: cover;
  border-radius: 4px;
  flex-shrink: 0;
}

.picker-name {
  flex: 1;
  font-size: var(--font-size-body, 13px);
  line-height: 1.4;
}

.picker-footer {
  display: flex;
  justify-content: center;
  padding-top: 4px;
}
</style>
