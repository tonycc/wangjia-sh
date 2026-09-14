<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useProjectProductStore } from "../../stores/projectProduct";
import { useProjectStore } from "../../stores/project";
import type { ProductCatalogItem, ProjectProduct } from "../../projects/projectProduct.types";
import { useLocalPagination } from "../../composables/useLocalPagination";

const props = defineProps<{ projectId: string }>();
const router = useRouter();
const identity = useIdentityStore();
const projectStore = useProjectStore();
const productStore = useProjectProductStore();

const searchKeyword = ref("");
const addDialogVisible = ref(false);
const addKeyword = ref("");
const addCategoryParentName = ref("");
const addCategoryName = ref("");
const addBrandName = ref("");
const addTagName = ref("");
const selectedProductIds = ref<string[]>([]);
const batchCodeDrafts = ref<Record<string, string>>({});
const formError = ref("");
const successMessage = ref("");
const editDialogVisible = ref(false);
const editingProduct = ref<ProjectProduct | null>(null);
const editCodeDraft = ref("");
const editFormError = ref("");

const project = computed(() => projectStore.currentProject);
const canWrite = computed(() => identity.hasPermission("project:write"));
const pageError = computed(() => projectStore.error || productStore.error);
const availableSecondCategories = computed(() => {
  const group = productStore.filterOptions.categoryGroups.find(
    (item) => item.name === addCategoryParentName.value,
  );
  return group?.children ?? [];
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedProjectProducts,
} = useLocalPagination(computed(() => productStore.products), [searchKeyword]);
const {
  currentPage: availablePage,
  pageSize: availablePageSize,
  total: availableTotal,
  pagedItems: pagedAvailableProducts,
} = useLocalPagination(computed(() => productStore.availableProducts), [
  addKeyword,
  addCategoryParentName,
  addCategoryName,
  addBrandName,
  addTagName,
]);

function syncBatchCodeDrafts() {
  const next = { ...batchCodeDrafts.value };
  for (const product of productStore.availableProducts) {
    if (!(product.id in next)) next[product.id] = "";
  }
  batchCodeDrafts.value = next;
}

async function loadProducts() {
  await productStore.loadProducts(props.projectId, searchKeyword.value);
}

async function search() {
  await loadProducts();
}

async function resetSearch() {
  searchKeyword.value = "";
  await loadProducts();
}

function resetAddForm() {
  addKeyword.value = "";
  addCategoryParentName.value = "";
  addCategoryName.value = "";
  addBrandName.value = "";
  addTagName.value = "";
  selectedProductIds.value = [];
  batchCodeDrafts.value = {};
  formError.value = "";
}

function openAdd() {
  resetAddForm();
  addDialogVisible.value = true;
  void loadAvailableProducts();
}

async function loadAvailableProducts() {
  await productStore.loadAvailableProducts(props.projectId, {
    keyword: addKeyword.value,
    categoryParentName: addCategoryParentName.value,
    categoryName: addCategoryName.value,
    brandName: addBrandName.value,
    tagName: addTagName.value,
  });
  syncBatchCodeDrafts();
}

function onAddFilterChange() {
  selectedProductIds.value = [];
  void loadAvailableProducts();
}

function onCategoryParentChange() {
  addCategoryName.value = "";
  onAddFilterChange();
}

function resetAddFilters() {
  addKeyword.value = "";
  addCategoryParentName.value = "";
  addCategoryName.value = "";
  addBrandName.value = "";
  addTagName.value = "";
  selectedProductIds.value = [];
  void loadAvailableProducts();
}

function onAvailableSelectionChange(selection: ProductCatalogItem[]) {
  const visibleIds = new Set(pagedAvailableProducts.value.map((product) => product.id));
  selectedProductIds.value = [
    ...selectedProductIds.value.filter((id) => !visibleIds.has(id)),
    ...selection.map((product) => product.id),
  ];
}

async function submitAdd() {
  formError.value = "";
  if (!selectedProductIds.value.length) {
    formError.value = "请至少选择一个产品";
    return;
  }
  const selectedIds = [...selectedProductIds.value];
  const selectedCount = selectedIds.length;
  try {
    await productStore.addProducts(
      props.projectId,
      selectedIds.map((productId) => ({
        productId,
        projectProductCode: batchCodeDrafts.value[productId] ?? "",
      })),
    );
    await loadProducts();
    addDialogVisible.value = false;
    successMessage.value = `已批量添加 ${selectedCount} 个产品`;
  } catch (err) {
    formError.value = err instanceof Error ? err.message : "添加产品失败";
  }
}

function openEditCode(product: ProjectProduct) {
  if (!canWrite.value) return;
  editingProduct.value = product;
  editCodeDraft.value = product.projectProductCode;
  editFormError.value = "";
  editDialogVisible.value = true;
}

async function submitEditCode() {
  const product = editingProduct.value;
  if (!canWrite.value || !product) return;
  editFormError.value = "";
  try {
    await productStore.updateProductCode(
      props.projectId,
      product.id,
      editCodeDraft.value,
    );
    editDialogVisible.value = false;
    editingProduct.value = null;
    successMessage.value = "项目产品编号已更新";
  } catch (err) {
    editFormError.value = err instanceof Error ? err.message : "更新项目产品编号失败";
  }
}

async function removeProduct(product: ProjectProduct) {
  if (!canWrite.value) return;
  formError.value = "";
  try {
    await productStore.removeProduct(props.projectId, product.id);
    await loadProducts();
    successMessage.value = "产品已移出本项目产品库";
  } catch (err) {
    formError.value = err instanceof Error ? err.message : "移出产品失败";
  }
}

function goProjectList() {
  router.push("/supply/projects");
}

onMounted(async () => {
  await Promise.all([
    projectStore.loadProject(props.projectId),
    loadProducts(),
    productStore.loadFilterOptions(props.projectId),
    loadAvailableProducts(),
  ]);
});
</script>

<template>
  <div class="ops-page project-product-page">
    <el-alert
      v-if="pageError"
      :title="pageError"
      type="error"
      show-icon
      @close="projectStore.error = ''; productStore.clearError()"
    />
    <el-alert
      v-if="formError"
      :title="formError"
      type="error"
      show-icon
      @close="formError = ''"
    />
    <el-alert
      v-if="successMessage"
      :title="successMessage"
      type="success"
      show-icon
      @close="successMessage = ''"
    />

    <template v-if="project">

      <section class="content-panel">
        <div class="filter-bar">
          <el-input
            v-model="searchKeyword"
            placeholder="搜索产品编号、产品名称或项目产品编号"
            clearable
            style="width: 320px"
            @keyup.enter="search"
          />
          <el-button type="primary" @click="search">搜索</el-button>
          <el-button @click="resetSearch">重置</el-button>
          <el-button v-if="canWrite" class="create-button" type="primary" @click="openAdd">
            添加产品
          </el-button>
        </div>
      </section>

      <section class="content-panel">
        <el-table
          :data="pagedProjectProducts"
          v-loading="productStore.productsLoading"
          class="data-table"
          empty-text="暂无项目产品"
          row-key="id"
          style="width: 100%"
        >
          <el-table-column prop="projectProductCode" label="项目产品编码" min-width="180" fixed="left">
            <template #default="{ row }">
              <span class="code-text">{{ row.projectProductCode || "未设置" }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="catalogCode" label="产品编号" width="180">
            <template #default="{ row }"><span class="code-text">{{ row.catalogCode }}</span></template>
          </el-table-column>
          <el-table-column prop="productName" label="产品名称" min-width="220" />
          <el-table-column prop="categoryName" label="类目" width="140" />
          <el-table-column prop="brandName" label="品牌" width="130" />
          <el-table-column label="标签" min-width="190">
            <template #default="{ row }">
              <div class="tag-cell">
                <el-tag v-for="tag in row.tagNames" :key="tag" size="small">{{ tag }}</el-tag>
                <span v-if="!row.tagNames.length">—</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column v-if="canWrite" label="操作" width="150" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openEditCode(row)">编辑</el-button>
              <el-popconfirm
                title="确定移出该项目产品吗？"
                confirm-button-text="移出"
                cancel-button-text="取消"
                @confirm="removeProduct(row)"
              >
                <template #reference>
                  <el-button link type="danger" size="small">移出</el-button>
                </template>
              </el-popconfirm>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="total > 0" class="table-footer">
          <span class="footer-total">共 {{ total }} 个项目产品</span>
          <el-pagination
            v-model:current-page="currentPage"
            v-model:page-size="pageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="total"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>
      </section>
    </template>

    <el-empty v-else-if="!projectStore.detailLoading && !pageError" description="项目不存在" />

    <el-dialog v-model="addDialogVisible" title="批量添加产品" width="960px">
      <el-alert
        v-if="formError"
        :title="formError"
        type="error"
        show-icon
        :closable="false"
        class="form-error"
      />
      <div class="batch-filter-bar">
        <el-input
          v-model="addKeyword"
          placeholder="搜索产品名称或产品编号"
          clearable
          style="width: 230px"
          @keyup.enter="loadAvailableProducts"
        />
        <el-select
          v-model="addCategoryParentName"
          clearable
          placeholder="一级类目"
          style="width: 150px"
          @change="onCategoryParentChange"
        >
          <el-option
            v-for="category in productStore.filterOptions.categoryGroups"
            :key="category.name"
            :label="category.name"
            :value="category.name"
          />
        </el-select>
        <el-select
          v-model="addCategoryName"
          clearable
          :disabled="!addCategoryParentName"
          placeholder="二级类目"
          style="width: 150px"
          @change="onAddFilterChange"
        >
          <el-option
            v-for="category in availableSecondCategories"
            :key="category"
            :label="category"
            :value="category"
          />
        </el-select>
        <el-select
          v-model="addBrandName"
          clearable
          placeholder="品牌"
          style="width: 150px"
          @change="onAddFilterChange"
        >
          <el-option v-for="brand in productStore.filterOptions.brands" :key="brand" :label="brand" :value="brand" />
        </el-select>
        <el-select
          v-model="addTagName"
          clearable
          placeholder="标签"
          style="width: 150px"
          @change="onAddFilterChange"
        >
          <el-option v-for="tag in productStore.filterOptions.tags" :key="tag" :label="tag" :value="tag" />
        </el-select>
        <el-button @click="resetAddFilters">重置筛选</el-button>
      </div>
      <el-table
        :data="pagedAvailableProducts"
        v-loading="productStore.availableProductsLoading"
        row-key="id"
        reserve-selection
        height="420"
        empty-text="没有符合条件的可添加产品"
        @selection-change="onAvailableSelectionChange"
      >
        <el-table-column type="selection" width="50" />
        <el-table-column label="项目产品编码" width="230">
          <template #default="{ row }">
            <el-input v-model="batchCodeDrafts[row.id]" size="small" placeholder="可选填" />
          </template>
        </el-table-column>
        <el-table-column prop="name" label="产品名称" min-width="220" />
        <el-table-column prop="categoryName" label="类目" width="140" />
        <el-table-column prop="brandName" label="品牌" width="130" />
        <el-table-column label="标签" min-width="180">
          <template #default="{ row }">
            <div class="tag-cell">
              <el-tag v-for="tag in row.tagNames" :key="tag" size="small">{{ tag }}</el-tag>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="availableTotal > 0" class="table-footer">
        <span class="footer-total">共 {{ availableTotal }} 个可添加产品</span>
        <el-pagination
          v-model:current-page="availablePage"
          v-model:page-size="availablePageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="availableTotal"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
      <div class="batch-selection-summary">已选择 {{ selectedProductIds.length }} 个产品，可分别填写项目产品编码。</div>
      <template #footer>
        <el-button @click="addDialogVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!selectedProductIds.length" @click="submitAdd">批量添加</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editDialogVisible" title="编辑项目产品编码" width="480px">
      <el-alert
        v-if="editFormError"
        :title="editFormError"
        type="error"
        show-icon
        :closable="false"
        class="form-error"
      />
      <el-form label-position="top">
        <el-form-item label="项目产品编码">
          <el-input
            v-model="editCodeDraft"
            placeholder="请输入项目产品编码"
            @keyup.enter="submitEditCode"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitEditCode">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.project-product-page { display: flex; flex-direction: column; gap: 18px; }
.create-button { margin-left: auto; }
.project-product-header { display: flex; align-items: center; justify-content: space-between; gap: 24px; }
.section-kicker { margin-bottom: 6px; color: var(--color-text-muted); font-size: 12px; }
.project-title-row { display: flex; align-items: center; gap: 14px; }
.project-title-row h2 { margin: 0; color: var(--color-text-heading); font-size: 20px; }
.project-address { margin: 8px 0 0; color: var(--color-text-secondary); }
.batch-filter-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
.batch-selection-summary { margin-top: 12px; color: var(--color-text-secondary); font-size: 13px; }
.tag-cell { display: flex; flex-wrap: wrap; gap: 4px; }
.form-error { margin-bottom: 14px; }
.field-hint { margin-top: 6px; color: var(--color-text-muted); font-size: 12px; line-height: 1.4; }
</style>
