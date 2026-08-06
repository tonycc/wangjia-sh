<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { getErrorMessage } from "../../api/client";
import type { CategoryItem, ProductItem, SkuItem } from "../../api/material";
import { useMaterialStore } from "../../stores/material";

const router = useRouter();
const store = useMaterialStore();
const errorMsg = ref("");
const keyword = ref("");
const primaryCategoryId = ref("");
const secondaryCategoryId = ref("");
const brandId = ref("");
const tagId = ref("");
const statusFilter = ref("");
const currentPage = ref(1);
const pageSize = ref(20);
const submitting = ref(false);

const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogId = ref("");
const dialogName = ref("");
const dialogPrimaryCategoryId = ref("");
const dialogCategoryId = ref("");
const dialogBrandId = ref("");
const dialogDescription = ref("");
const dialogPrice = ref("");
const dialogStatus = ref<"active" | "discontinued">("active");
const dialogTagIds = ref<string[]>([]);
const dialogSkuName = ref("");
const dialogSkuNameCustomized = ref(false);
const dialogSkuSpec = ref("");
const dialogSkuUnit = ref("");

const deleteDialogVisible = ref(false);
const deleteProductTarget = ref<ProductItem | null>(null);
const deleteProductSkus = ref<SkuItem[]>([]);
const deleteSkusLoading = ref(false);
const deleteSkusError = ref("");
const deleteSubmitting = ref(false);

const primaryCategories = computed(() => store.categoryTree);
const secondaryCategories = computed(() => {
  if (!primaryCategoryId.value) {
    return store.categoryTree.flatMap((category) => category.children);
  }
  return store.categoryTree.find((category) => category.id === primaryCategoryId.value)?.children ?? [];
});
const allSecondaryCategories = computed(() => store.categoryTree.flatMap((category) => category.children));
const dialogSecondaryCategories = computed(
  () => store.categoryTree.find(
    (category) => category.id === dialogPrimaryCategoryId.value,
  )?.children ?? [],
);
const activeTagGroups = computed(() => store.tagGroups.filter((group) => group.status === "active"));

const categoryById = computed(() => new Map(
  allSecondaryCategories.value.map((category) => [category.id, category]),
));
const categoryParentById = computed(() => {
  const result = new Map<string, CategoryItem>();
  for (const parent of store.categoryTree) {
    for (const child of parent.children) result.set(child.id, parent);
  }
  return result;
});
const brandById = computed(() => new Map(store.brands.map((brand) => [brand.id, brand])));

function getBrandName(brandIdValue: string | null) {
  if (!brandIdValue) return "未设置品牌";
  return brandById.value.get(brandIdValue)?.name || "—";
}

function formatTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

watch(dialogName, (name) => {
  if (!dialogIsEdit.value && !dialogSkuNameCustomized.value) {
    dialogSkuName.value = name;
  }
});

const filteredProducts = computed(() => {
  const normalizedKeyword = keyword.value.trim().toLocaleLowerCase();
  const primaryLeafIds = new Set(
    primaryCategories.value.find((category) => category.id === primaryCategoryId.value)
      ?.children.map((category) => category.id) ?? [],
  );
  return store.products.filter((product) => {
    if (normalizedKeyword
      && !product.name.toLocaleLowerCase().includes(normalizedKeyword)
      && !product.code.toLocaleLowerCase().includes(normalizedKeyword)) return false;
    if (secondaryCategoryId.value && product.category_id !== secondaryCategoryId.value) return false;
    if (primaryCategoryId.value && !primaryLeafIds.has(product.category_id)) return false;
    if (brandId.value && product.brand_id !== brandId.value) return false;
    if (tagId.value && !product.tags.some((tag) => tag.id === tagId.value)) return false;
    if (statusFilter.value && product.status !== statusFilter.value) return false;
    return true;
  });
});

const pagedProducts = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value;
  return filteredProducts.value.slice(start, start + pageSize.value);
});

watch(
  [keyword, primaryCategoryId, secondaryCategoryId, brandId, tagId, statusFilter, pageSize],
  () => {
    currentPage.value = 1;
  },
);

watch(
  () => filteredProducts.value.length,
  (total) => {
    const maxPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (currentPage.value > maxPage) currentPage.value = maxPage;
  },
);

function selectPrimaryCategory(value: string) {
  primaryCategoryId.value = value;
  secondaryCategoryId.value = "";
}

function selectDialogPrimaryCategory(value: string) {
  dialogPrimaryCategoryId.value = value;
  dialogCategoryId.value = "";
}

function openCreate() {
  dialogIsEdit.value = false;
  dialogId.value = "";
  const selectedParent = categoryParentById.value.get(secondaryCategoryId.value);
  dialogPrimaryCategoryId.value = selectedParent?.id || primaryCategoryId.value;
  dialogName.value = "";
  dialogCategoryId.value = selectedParent ? secondaryCategoryId.value : "";
  dialogBrandId.value = brandId.value;
  dialogDescription.value = "";
  dialogPrice.value = "";
  dialogStatus.value = "active";
  dialogTagIds.value = [];
  dialogSkuNameCustomized.value = false;
  dialogSkuName.value = "";
  dialogSkuSpec.value = "";
  dialogSkuUnit.value = "";
  dialogVisible.value = true;
}

function openEdit(product: ProductItem) {
  dialogIsEdit.value = true;
  dialogId.value = product.id;
  dialogName.value = product.name;
  dialogPrimaryCategoryId.value = categoryParentById.value.get(product.category_id)?.id || "";
  dialogCategoryId.value = product.category_id;
  dialogBrandId.value = product.brand_id || "";
  dialogDescription.value = product.description || "";
  dialogStatus.value = product.status === "discontinued" ? "discontinued" : "active";
  dialogTagIds.value = product.tags.map((tag) => tag.id);
  dialogVisible.value = true;
}

async function submitProduct() {
  errorMsg.value = "";
  if (
    !dialogName.value.trim()
    || !dialogPrimaryCategoryId.value
    || !dialogCategoryId.value
    || (
      !dialogIsEdit.value
      && (!dialogSkuName.value.trim() || !dialogSkuUnit.value.trim())
    )
  ) {
    errorMsg.value = dialogIsEdit.value
      ? "请填写产品名称、一级类目和二级类目"
      : "请填写产品名称、一级类目、二级类目以及首个 SKU 的名称和单位";
    return;
  }
  const normalizedPrice = dialogPrice.value.trim();
  if (normalizedPrice && !/^\d+(\.\d{1,2})?$/.test(normalizedPrice)) {
    errorMsg.value = "价格必须是大于等于 0 的数字，最多保留两位小数";
    return;
  }
  submitting.value = true;
  try {
    if (dialogIsEdit.value) {
      await store.editProduct(dialogId.value, {
        name: dialogName.value,
        category_id: dialogCategoryId.value,
        brand_id: dialogBrandId.value || null,
        description: dialogDescription.value || null,
        status: dialogStatus.value,
        tag_ids: dialogTagIds.value,
      });
    } else {
      await store.addProduct({
        name: dialogName.value,
        category_id: dialogCategoryId.value,
        brand_id: dialogBrandId.value || null,
        description: dialogDescription.value || null,
        price: normalizedPrice || null,
        tag_ids: dialogTagIds.value,
        initial_sku: {
          name: dialogSkuName.value,
          spec: dialogSkuSpec.value || null,
          unit: dialogSkuUnit.value,
        },
      });
    }
    dialogVisible.value = false;
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  } finally {
    submitting.value = false;
  }
}

async function removeProduct(product: ProductItem) {
  deleteProductTarget.value = product;
  deleteProductSkus.value = [];
  deleteSkusError.value = "";
  deleteDialogVisible.value = true;
  deleteSkusLoading.value = true;
  try {
    deleteProductSkus.value = await store.listProductSkus(product.id);
  } catch (error) {
    deleteSkusError.value = getErrorMessage(error);
  } finally {
    deleteSkusLoading.value = false;
  }
}

async function confirmDeleteProduct() {
  const product = deleteProductTarget.value;
  if (!product || deleteSkusLoading.value || deleteSkusError.value) return;
  deleteSubmitting.value = true;
  errorMsg.value = "";
  try {
    await store.removeProduct(product.id);
    deleteDialogVisible.value = false;
  } catch (error) {
    errorMsg.value = getErrorMessage(error);
  } finally {
    deleteSubmitting.value = false;
  }
}

function resetDeleteDialog() {
  deleteProductTarget.value = null;
  deleteProductSkus.value = [];
  deleteSkusError.value = "";
  deleteSkusLoading.value = false;
}

function skuStatusLabel(status: string) {
  return status === "active" ? "启用" : "已停用";
}

function openDetail(product: ProductItem) {
  void router.push(`/supply/materials/products/${encodeURIComponent(product.id)}`);
}

onMounted(async () => {
  await Promise.all([
    store.loadProducts(),
    store.loadCategories(),
    store.loadBrands(),
    store.loadTagGroups(),
  ]);
});
</script>

<template>
  <div class="ops-page">
    <el-alert
      v-if="errorMsg || store.error"
      :title="errorMsg || store.error"
      type="error"
      show-icon
      @close="errorMsg = ''; store.clearError()"
    />

    <section class="content-panel filter-panel">
      <div class="filter-bar product-filter-bar">
        <el-input v-model="keyword" clearable placeholder="搜索产品名称或产品编号" style="width: 230px" />
        <el-select
          :model-value="primaryCategoryId"
          clearable
          placeholder="一级类目"
          style="width: 160px"
          @update:model-value="selectPrimaryCategory"
        >
          <el-option v-for="category in primaryCategories" :key="category.id" :label="category.name" :value="category.id" />
        </el-select>
        <el-select v-model="secondaryCategoryId" clearable placeholder="二级类目" style="width: 160px">
          <el-option v-for="category in secondaryCategories" :key="category.id" :label="category.name" :value="category.id" />
        </el-select>
        <el-select v-model="brandId" clearable placeholder="品牌" style="width: 150px">
          <el-option v-for="brand in store.brands" :key="brand.id" :label="brand.name" :value="brand.id" />
        </el-select>
        <el-select v-model="tagId" clearable placeholder="标签" style="width: 150px">
          <el-option-group v-for="group in store.tagGroups" :key="group.id" :label="group.name">
            <el-option v-for="tag in group.tags" :key="tag.id" :label="tag.name" :value="tag.id" />
          </el-option-group>
        </el-select>
        <el-select v-model="statusFilter" clearable placeholder="状态" style="width: 120px">
          <el-option label="启用" value="active" />
          <el-option label="已停用" value="discontinued" />
        </el-select>
        <el-button type="primary" class="create-button" @click="openCreate">新建产品</el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="pagedProducts"
        v-loading="store.productsLoading"
        class="data-table"
        empty-text="暂无产品"
        row-key="id"
        style="width: 100%"
      >
        <el-table-column label="产品编号" width="170">
          <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
        </el-table-column>
        <el-table-column prop="name" label="产品名称" min-width="210" />
        <el-table-column label="类目" min-width="180">
          <template #default="{ row }">
            {{ categoryParentById.get(row.category_id)?.name || "—" }}
            / {{ categoryById.get(row.category_id)?.name || "—" }}
          </template>
        </el-table-column>
        <el-table-column label="品牌" min-width="130">
          <template #default="{ row }">{{ getBrandName(row.brand_id) }}</template>
        </el-table-column>
        <el-table-column label="价格" width="140">
          <template #default="{ row }">{{ row.price || "—" }}</template>
        </el-table-column>
        <el-table-column label="标签" min-width="210">
          <template #default="{ row }">
            <div class="tag-cell">
              <el-tag v-for="tag in row.tags" :key="tag.id" size="small">{{ tag.name }}</el-tag>
              <span v-if="row.tags.length === 0">—</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small">
              {{ row.status === "active" ? "启用" : "已停用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="更新时间" width="170">
          <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="removeProduct(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="filteredProducts.length > 0" class="product-pagination">
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="filteredProducts.length"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>

    <el-dialog v-model="dialogVisible" :title="dialogIsEdit ? '编辑产品' : '新建产品'" width="620px">
      <el-form label-position="top">
        <el-form-item label="产品名称">
          <el-input v-model="dialogName" data-field="product-name" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="一级类目">
            <el-select
              :model-value="dialogPrimaryCategoryId"
              data-field="product-primary-category"
              placeholder="请先选择一级类目"
              style="width: 100%"
              @update:model-value="selectDialogPrimaryCategory"
            >
              <el-option v-for="category in store.categoryTree" :key="category.id" :label="category.name" :value="category.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="二级类目">
            <el-select
              v-model="dialogCategoryId"
              data-field="product-secondary-category"
              :disabled="!dialogPrimaryCategoryId"
              placeholder="请选择二级类目"
              style="width: 100%"
            >
              <el-option v-for="category in dialogSecondaryCategories" :key="category.id" :label="category.name" :value="category.id" />
            </el-select>
          </el-form-item>
        </div>
        <el-form-item label="品牌（选填）">
          <el-select
            v-model="dialogBrandId"
            clearable
            data-field="product-brand"
            placeholder="不选择品牌"
            style="width: 100%"
          >
            <el-option v-for="brand in store.brands" :key="brand.id" :label="brand.name" :value="brand.id" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="!dialogIsEdit" label="价格（元，选填）">
          <el-input
            v-model="dialogPrice"
            data-field="product-price"
            min="0"
            placeholder="如：128.00"
            step="0.01"
            type="number"
          />
        </el-form-item>
        <el-form-item label="产品标签">
          <div class="tag-selector">
            <div v-for="group in activeTagGroups" :key="group.id" class="tag-selector-group">
              <strong>{{ group.name }}</strong>
              <el-checkbox-group v-model="dialogTagIds">
                <el-checkbox v-for="tag in group.tags.filter((item) => item.status === 'active')" :key="tag.id" :value="tag.id">
                  {{ tag.name }}
                </el-checkbox>
              </el-checkbox-group>
            </div>
            <span v-if="activeTagGroups.length === 0">请先在标签管理中创建可用标签</span>
          </div>
        </el-form-item>
        <el-form-item label="描述（选填)">
          <el-input v-model="dialogDescription" type="textarea" :rows="3" />
        </el-form-item>
        <section v-if="!dialogIsEdit" class="initial-sku-section" data-section="initial-sku">
          <div>
            <h4>首个 SKU</h4>
            <p>产品与首个 SKU 将同时创建，Code 均由系统自动生成。</p>
          </div>
          <el-form-item label="SKU 名称">
            <el-input
              v-model="dialogSkuName"
              data-field="initial-sku-name"
              @input="dialogSkuNameCustomized = true"
            />
          </el-form-item>
          <div class="form-grid">
            <el-form-item label="规格（选填）">
              <el-input v-model="dialogSkuSpec" placeholder="如：哑光黑 / 300mm" />
            </el-form-item>
            <el-form-item label="单位">
              <el-select
                v-model="dialogSkuUnit"
                allow-create
                data-field="initial-sku-unit"
                filterable
                placeholder="请选择或输入单位"
                style="width: 100%"
              >
                <el-option label="件" value="piece" />
                <el-option label="套" value="set" />
                <el-option label="米" value="m" />
                <el-option label="平方米" value="m2" />
                <el-option label="箱" value="box" />
              </el-select>
            </el-form-item>
          </div>
        </section>
        <el-form-item v-if="dialogIsEdit" label="状态">
          <el-radio-group v-model="dialogStatus">
            <el-radio-button value="active">启用</el-radio-button>
            <el-radio-button value="discontinued">停用</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitProduct">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="deleteDialogVisible"
      title="删除产品"
      width="760px"
      :close-on-click-modal="false"
      @closed="resetDeleteDialog"
    >
      <template v-if="deleteProductTarget">
        <el-alert
          title="删除产品时，产品下的 SKU 也会一并删除。"
          type="warning"
          :closable="false"
          show-icon
        />
        <p class="delete-confirm-copy">
          确定删除产品「{{ deleteProductTarget.name }}」吗？以下 SKU 将一并删除：
        </p>
        <div v-if="deleteSkusLoading" class="delete-sku-loading" v-loading="deleteSkusLoading">
          正在加载 SKU 信息…
        </div>
        <el-alert
          v-else-if="deleteSkusError"
          :title="deleteSkusError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-table
          v-else-if="deleteProductSkus.length > 0"
          :data="deleteProductSkus"
          class="delete-sku-table"
          row-key="id"
        >
          <el-table-column prop="name" label="SKU 名称" min-width="190" />
          <el-table-column label="SKU Code" min-width="170">
            <template #default="{ row }"><span class="code-text">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="spec" label="规格" min-width="150">
            <template #default="{ row }">{{ row.spec || "—" }}</template>
          </el-table-column>
          <el-table-column prop="unit" label="单位" width="90" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">{{ skuStatusLabel(row.status) }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="该产品暂无 SKU" />
      </template>
      <template #footer>
        <el-button @click="deleteDialogVisible = false">取消</el-button>
        <el-button
          type="danger"
          :loading="deleteSubmitting"
          :disabled="deleteSkusLoading || Boolean(deleteSkusError)"
          @click="confirmDeleteProduct"
        >
          确认删除
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.product-filter-bar {
  flex-wrap: wrap;
}

.product-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--spacing-card);
}

.delete-confirm-copy {
  margin: 16px 0;
  color: var(--color-text-regular);
}

.delete-sku-table {
  margin-top: 12px;
}

.delete-sku-loading {
  min-height: 96px;
  padding: 24px;
  color: var(--color-text-muted);
  text-align: center;
}

.create-button {
  margin-left: auto;
}

.tag-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.tag-selector {
  display: grid;
  gap: 12px;
  width: 100%;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
}

.tag-selector-group {
  display: grid;
  grid-template-columns: 90px 1fr;
  gap: 12px;
}

.initial-sku-section {
  display: grid;
  gap: 12px;
  margin-top: 18px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-surface-muted);
}

.initial-sku-section h4,
.initial-sku-section p {
  margin: 0;
}

.initial-sku-section p {
  margin-top: 4px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

@media (max-width: 720px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>
