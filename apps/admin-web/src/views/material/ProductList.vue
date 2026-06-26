<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { useRouter } from "vue-router";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { CategoryItem, ProductItem } from "../../api/material";

const router = useRouter();
const store = useMaterialStore();
const errorMsg = ref("");
const selectedEngineeringId = ref("");
const selectedMaterialTypeId = ref("");

const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogCode = ref("");
const dialogName = ref("");
const dialogCategoryId = ref("");
const dialogBrandId = ref("");
const dialogDescription = ref("");

const engineeringCategories = computed(() => store.categoryTree);
const materialTypeOptions = computed(() => {
  if (!selectedEngineeringId.value) {
    return store.categoryTree.flatMap((item) => item.children);
  }
  return store.categoryTree.find((item) => item.id === selectedEngineeringId.value)?.children ?? [];
});

const brandById = computed(() => new Map(store.brands.map((item) => [item.id, item])));
const categoryById = computed(() => {
  const result = new Map<string, CategoryItem>();
  function walk(nodes: CategoryItem[]) {
    for (const item of nodes) {
      result.set(item.id, item);
      walk(item.children);
    }
  }
  walk(store.categoryTree);
  return result;
});

const filteredProducts = computed(() => store.products.filter((product) => {
  if (selectedMaterialTypeId.value) return product.category_id === selectedMaterialTypeId.value;
  if (!selectedEngineeringId.value) return true;
  const engineering = store.categoryTree.find((item) => item.id === selectedEngineeringId.value);
  return engineering?.children.some((child) => child.id === product.category_id) ?? false;
}));

function selectEngineering(id: string) {
  selectedEngineeringId.value = id;
  selectedMaterialTypeId.value = "";
}

function selectMaterialType(id: string) {
  selectedMaterialTypeId.value = id;
}

function flattenCategories(nodes: CategoryItem[]): { id: string; name: string }[] {
  const result: { id: string; name: string }[] = [];
  function walk(items: CategoryItem[]) {
    for (const item of items) {
      result.push({ id: item.id, name: item.name });
      walk(item.children);
    }
  }
  walk(nodes);
  return result;
}

function fallbackImage(product: ProductItem) {
  return product.image_url?.startsWith("data:image") ? product.image_url : `data:image/svg+xml;utf8,${encodeURIComponent(`
    <svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480">
      <rect width="640" height="480" rx="18" fill="#f8fafc"/>
      <rect x="92" y="96" width="456" height="240" rx="24" fill="#eef2f7"/>
      <text x="320" y="390" text-anchor="middle" font-family="Arial, sans-serif" font-size="26" font-weight="700" fill="#6b7280">${product.model || product.code}</text>
    </svg>
  `)}`;
}

function handleImageError(event: Event, product: ProductItem) {
  const image = event.currentTarget as HTMLImageElement;
  image.src = fallbackImage(product);
}

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  dialogCode.value = "";
  dialogName.value = "";
  dialogCategoryId.value = selectedMaterialTypeId.value;
  dialogBrandId.value = "";
  dialogDescription.value = "";
  dialogVisible.value = true;
}

function openEdit(row: ProductItem) {
  dialogIsEdit.value = true;
  dialogId.value = row.id;
  dialogCode.value = row.code;
  dialogName.value = row.name;
  dialogCategoryId.value = row.category_id;
  dialogBrandId.value = row.brand_id;
  dialogDescription.value = row.description || "";
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  try {
    if (dialogIsEdit.value) {
      await store.editProduct(dialogId.value, {
        name: dialogName.value || undefined,
        description: dialogDescription.value || undefined,
      });
    } else {
      await store.addProduct({
        code: dialogCode.value,
        name: dialogName.value,
        category_id: dialogCategoryId.value,
        brand_id: dialogBrandId.value,
        description: dialogDescription.value || undefined,
      });
    }
    dialogVisible.value = false;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

async function handleDelete(row: ProductItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除产品「${row.name}」吗？`,
      "删除产品",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.removeProduct(row.id);
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

function openDetail(product: ProductItem) {
  router.push(`/supply/materials/products/${encodeURIComponent(product.id)}`);
}

onMounted(async () => {
  await Promise.all([store.loadProducts(), store.loadCategories(), store.loadBrands()]);
});
</script>

<template>
  <div class="product-page">
    <el-alert
      v-if="errorMsg || store.error"
      :title="errorMsg || store.error"
      type="error"
      show-icon
      @close="errorMsg = ''; store.clearError()"
    />

    <section class="content-panel product-filter-panel">
      <div class="filter-row" data-section="engineering-categories">
        <span class="filter-label">工程分类</span>
        <div class="filter-options">
          <button
            class="filter-chip"
            :class="{ active: selectedEngineeringId === '' }"
            data-filter-engineering="all"
            @click="selectEngineering('')"
          >
            全部
          </button>
          <button
            v-for="item in engineeringCategories"
            :key="item.id"
            class="filter-chip"
            :class="{ active: selectedEngineeringId === item.id }"
            :data-filter-engineering="item.id"
            @click="selectEngineering(item.id)"
          >
            {{ item.name }}
          </button>
        </div>
      </div>

      <div class="filter-row" data-section="material-types">
        <span class="filter-label">材料类型</span>
        <div class="filter-options">
          <button
            class="filter-chip"
            :class="{ active: selectedMaterialTypeId === '' }"
            data-filter-category="all"
            @click="selectMaterialType('')"
          >
            全部
          </button>
          <button
            v-for="item in materialTypeOptions"
            :key="item.id"
            class="filter-chip"
            :class="{ active: selectedMaterialTypeId === item.id }"
            :data-filter-category="item.id"
            @click="selectMaterialType(item.id)"
          >
            {{ item.name }}
          </button>
        </div>
      </div>
    </section>

    <section class="content-panel product-grid-panel" v-loading="store.productsLoading">
      <div class="panel-toolbar">
        <div>
          <h2 class="panel-title">产品管理</h2>
          <p class="panel-subtitle">{{ filteredProducts.length }} 个产品</p>
        </div>
        <el-button type="primary" @click="openCreate">新建产品</el-button>
      </div>

      <div v-if="filteredProducts.length > 0" class="product-grid">
        <button
          v-for="product in filteredProducts"
          :key="product.id"
          class="product-card"
          :data-product-card="product.id"
          @click="openDetail(product)"
        >
          <span class="product-code">{{ product.system_code || product.code }}</span>
          <span class="product-image-wrap">
            <img
              :src="product.image_url || fallbackImage(product)"
              :alt="product.name"
              @error="handleImageError($event, product)"
            />
          </span>
          <span class="product-name">{{ product.name }}</span>
          <span class="tag-list">
            <span v-for="tag in product.tags.slice(0, 9)" :key="tag" class="product-tag">{{ tag }}</span>
          </span>
          <span class="product-meta">型号：{{ product.model || "-" }}</span>
          <span class="product-divider"></span>
          <span class="product-footer">
            <span>系统编码：{{ product.system_code || product.code }}</span>
            <span class="card-actions">
              <span role="button" tabindex="0" @click.stop="openEdit(product)">编辑</span>
              <span role="button" tabindex="0" @click.stop="handleDelete(product)">删除</span>
            </span>
          </span>
        </button>
      </div>

      <el-empty v-else description="暂无匹配产品" />
    </section>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogIsEdit ? '编辑产品' : '新建产品'"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item label="产品 Code" v-if="!dialogIsEdit">
          <el-input v-model="dialogCode" placeholder="如：floor_tile_800" />
        </el-form-item>
        <el-form-item label="产品名称">
          <el-input v-model="dialogName" placeholder="如：800x800 地砖" />
        </el-form-item>
        <el-form-item label="所属类目">
          <el-select v-model="dialogCategoryId" placeholder="选择类目" style="width: 100%">
            <el-option
              v-for="item in flattenCategories(store.categoryTree)"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="所属品牌">
          <el-select v-model="dialogBrandId" placeholder="选择品牌" style="width: 100%">
            <el-option
              v-for="item in store.brands"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="描述（选填）">
          <el-input
            v-model="dialogDescription"
            type="textarea"
            :rows="2"
            placeholder="产品简要说明"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="handleSubmit">
          {{ dialogIsEdit ? "保存" : "创建" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.product-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.product-filter-panel {
  display: grid;
  gap: 12px;
}

.filter-row {
  display: grid;
  grid-template-columns: 92px 1fr;
  align-items: start;
  gap: 12px;
}

.filter-label {
  padding-top: 6px;
  color: var(--color-text-secondary);
  font-size: 15px;
  font-weight: 700;
}

.filter-options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.filter-chip {
  min-height: 32px;
  padding: 6px 14px;
  border: 1px solid transparent;
  border-radius: var(--radius-button);
  color: var(--color-text-secondary);
  background: var(--color-bg-page);
  font-size: var(--font-size-body);
  font-weight: 600;
  line-height: 1.3;
  cursor: pointer;
}

.filter-chip:hover {
  color: var(--color-primary);
  background: var(--color-primary-light);
}

.filter-chip.active {
  color: #fff;
  background: var(--color-primary);
}

.product-grid-panel {
  padding: 18px;
}

.panel-toolbar {
  margin-bottom: 16px;
}

.panel-title {
  margin: 0;
}

.panel-subtitle {
  margin: 4px 0 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.product-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(220px, 1fr));
  gap: 18px;
}

.product-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  min-height: 352px;
  padding: 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-base);
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.product-card:hover {
  border-color: var(--color-primary);
  box-shadow: 0 8px 22px rgb(15 23 42 / 8%);
}

.product-code {
  color: var(--color-text-muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--font-size-caption);
  font-weight: 700;
}

.product-image-wrap {
  display: grid;
  place-items: center;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  border-radius: 7px;
  background: var(--color-bg-page);
}

.product-image-wrap img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.product-name {
  display: -webkit-box;
  min-height: 44px;
  overflow: hidden;
  color: var(--color-text-heading);
  font-size: 15px;
  font-weight: 700;
  line-height: 1.45;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.product-tag {
  padding: 3px 6px;
  border-radius: var(--radius-tag);
  color: var(--color-primary);
  background: var(--color-primary-light);
  font-size: var(--font-size-caption);
  font-weight: 600;
  line-height: 1.3;
}

.product-meta,
.product-footer {
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
  line-height: 1.5;
}

.product-divider {
  display: block;
  height: 1px;
  margin-top: auto;
  background: var(--color-border);
}

.product-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.card-actions {
  display: inline-flex;
  gap: 8px;
  color: var(--color-primary);
  white-space: nowrap;
}

.card-actions span:last-child {
  color: var(--color-danger);
}

@media (max-width: 1280px) {
  .product-grid {
    grid-template-columns: repeat(3, minmax(220px, 1fr));
  }
}
</style>
