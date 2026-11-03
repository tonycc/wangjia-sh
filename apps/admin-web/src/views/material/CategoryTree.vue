<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { useRouter } from "vue-router";
import { useMaterialStore } from "../../stores/material";
import { getErrorMessage } from "../../api/client";
import type { CategoryItem } from "../../api/material";
import { useLocalPagination } from "../../composables/useLocalPagination";

const router = useRouter();
const store = useMaterialStore();
const errorMsg = ref("");
const selectedEngineeringId = ref("");

const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const dialogKind = ref<"engineering" | "material">("engineering");
const dialogId = ref("");
const dialogName = ref("");
const dialogParentId = ref("");
const dialogSortOrder = ref(0);
const dialogDescription = ref("");
const submitting = ref(false);

const engineeringCategories = computed(() => store.categoryTree);
const selectedEngineering = computed(() => {
  return engineeringCategories.value.find((item) => item.id === selectedEngineeringId.value)
    ?? engineeringCategories.value[0]
    ?? null;
});

const materialTypes = computed(() => selectedEngineering.value?.children ?? []);
const {
  currentPage: engineeringPage,
  pageSize: engineeringPageSize,
  total: engineeringTotal,
  pagedItems: pagedEngineeringCategories,
} = useLocalPagination(engineeringCategories);
const {
  currentPage: materialPage,
  pageSize: materialPageSize,
  total: materialTotal,
  pagedItems: pagedMaterialTypes,
} = useLocalPagination(materialTypes, [selectedEngineeringId]);
const dialogTitle = computed(() => {
  if (dialogIsEdit.value) return dialogKind.value === "engineering" ? "编辑一级类目" : "编辑二级类目";
  return dialogKind.value === "engineering" ? "新建一级类目" : "新建二级类目";
});

function ensureSelectedEngineering() {
  if (selectedEngineeringId.value && engineeringCategories.value.some((item) => item.id === selectedEngineeringId.value)) return;
  selectedEngineeringId.value = engineeringCategories.value[0]?.id ?? "";
}

function selectEngineering(row: CategoryItem) {
  selectedEngineeringId.value = row.id;
}

function openCategoryProducts(row: CategoryItem) {
  const { href } = router.resolve({
    path: "/supply/materials/products",
    query: { secondary_category_id: row.id },
  });
  window.open(href, "_blank", "noopener,noreferrer");
}

function openCreateEngineering() {
  dialogIsEdit.value = false;
  dialogKind.value = "engineering";
  dialogId.value = "";
  dialogName.value = "";
  dialogParentId.value = "";
  dialogSortOrder.value = engineeringCategories.value.length * 10 + 10;
  dialogDescription.value = "";
  dialogVisible.value = true;
}

function openCreateMaterial() {
  if (!selectedEngineering.value) return;
  dialogIsEdit.value = false;
  dialogKind.value = "material";
  dialogId.value = "";
  dialogName.value = "";
  dialogParentId.value = selectedEngineering.value.id;
  dialogSortOrder.value = materialTypes.value.length * 10 + 10;
  dialogDescription.value = "";
  dialogVisible.value = true;
}

function openEdit(row: CategoryItem, kind: "engineering" | "material") {
  dialogIsEdit.value = true;
  dialogKind.value = kind;
  dialogId.value = row.id;
  dialogName.value = row.name;
  dialogParentId.value = row.parent_id || "";
  dialogSortOrder.value = row.sort_order;
  dialogDescription.value = row.description || "";
  dialogVisible.value = true;
}

async function handleSubmit() {
  errorMsg.value = "";
  if (!dialogName.value.trim()) {
    errorMsg.value = "类目名称不能为空";
    return;
  }
  submitting.value = true;
  try {
    if (dialogIsEdit.value) {
      await store.editCategory(dialogId.value, {
        name: dialogName.value || undefined,
        sort_order: dialogSortOrder.value,
        description: dialogDescription.value || null,
      });
    } else {
      await store.addCategory({
        name: dialogName.value,
        parent_id: dialogKind.value === "material" ? dialogParentId.value : undefined,
        sort_order: dialogSortOrder.value,
        description: dialogDescription.value || null,
      });
    }
    dialogVisible.value = false;
    ensureSelectedEngineering();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  } finally {
    submitting.value = false;
  }
}

async function handleDelete(row: CategoryItem, kind: "engineering" | "material") {
  const label = kind === "engineering" ? "一级类目" : "二级类目";
  const message = kind === "engineering"
    ? `确定要删除一级类目「${row.name}」吗？请先删除其下二级类目。`
    : `确定要删除二级类目「${row.name}」吗？`;
  try {
    await ElMessageBox.confirm(
      message,
      `删除${label}`,
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  try {
    await store.removeCategory(row.id);
    ensureSelectedEngineering();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
}

onMounted(async () => {
  try {
    await store.loadCategories();
    ensureSelectedEngineering();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  }
});
</script>

<template>
  <div class="category-page">
    <el-alert
      v-if="errorMsg || store.error"
      :title="errorMsg || store.error"
      type="error"
      show-icon
      @close="errorMsg = ''; store.clearError()"
    />

    <section class="category-guide content-panel">
      <div>
        <p>类目固定支持两级；产品只能归属二级类目。一级、二级类目均可由租户自定义维护。</p>
      </div>
    </section>

    <section class="category-maintenance-grid">
      <div class="content-panel category-panel" data-section="engineering-maintenance">
        <div class="panel-heading">
          <div>
            <h3>一级类目</h3>
            <p>如卫浴五金、厨卫电器、室内装修材料。</p>
          </div>
          <el-button type="primary" @click="openCreateEngineering">新建一级类目</el-button>
        </div>

        <div class="category-list" v-loading="store.categoriesLoading">
          <button
            v-for="item in pagedEngineeringCategories"
            :key="item.id"
            class="engineering-row"
            :class="{ active: selectedEngineering?.id === item.id }"
            :data-engineering-category="item.id"
            @click="selectEngineering(item)"
          >
            <span>
              <strong>{{ item.name }}</strong>
              <small>{{ item.code }}</small>
            </span>
            <span class="row-count">{{ item.children.length }} 个二级类目</span>
          </button>
          <el-empty v-if="engineeringCategories.length === 0 && !store.categoriesLoading" description="暂无一级类目" />
          <div v-if="engineeringTotal > 0" class="local-pagination">
            <el-pagination
              v-model:current-page="engineeringPage"
              v-model:page-size="engineeringPageSize"
              :page-sizes="[10, 20, 50, 100]"
              :total="engineeringTotal"
              background
              layout="total, sizes, prev, pager, next"
              size="small"
            />
          </div>
        </div>

        <div v-if="selectedEngineering" class="panel-foot-actions">
          <el-button size="small" @click="openEdit(selectedEngineering, 'engineering')">编辑选中分类</el-button>
          <el-button size="small" type="danger" plain @click="handleDelete(selectedEngineering, 'engineering')">
            删除选中分类
          </el-button>
        </div>
      </div>

      <div class="content-panel category-panel" data-section="material-type-maintenance">
        <div class="panel-heading">
          <div>
            <h3>{{ selectedEngineering?.name || "-" }}下的二级类目</h3>
            <p>产品创建和编辑时只能选择这里维护的二级类目。</p>
          </div>
          <el-button type="primary" :disabled="!selectedEngineering" @click="openCreateMaterial">
            新建二级类目
          </el-button>
        </div>

        <el-table
          :data="pagedMaterialTypes"
          v-loading="store.categoriesLoading"
          row-key="id"
          class="data-table"
          style="width: 100%"
        >
          <el-table-column prop="name" label="二级类目" min-width="160" />
          <el-table-column prop="code" label="Code" min-width="150">
            <template #default="{ row }">
              <span class="code-text">{{ row.code }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="sort_order" label="排序" width="90" />
          <el-table-column label="操作" width="230" fixed="right">
            <template #default="{ row }">
              <el-button
                size="small"
                text
                type="primary"
                data-action="view-products"
                @click="openCategoryProducts(row)"
              >
                查看产品
              </el-button>
              <el-button size="small" text @click="openEdit(row, 'material')">编辑</el-button>
              <el-button size="small" text type="danger" @click="handleDelete(row, 'material')">
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="materialTotal > 0" class="local-pagination">
          <el-pagination
            v-model:current-page="materialPage"
            v-model:page-size="materialPageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="materialTotal"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>

        <el-empty v-if="materialTypes.length === 0 && !store.categoriesLoading" description="暂无二级类目" />
      </div>
    </section>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogTitle"
      width="480px"
    >
      <el-form label-position="top">
        <el-form-item :label="dialogKind === 'engineering' ? '一级类目名称' : '二级类目名称'">
          <el-input v-model="dialogName" placeholder="请输入名称" />
        </el-form-item>
        <el-form-item label="所属一级类目" v-if="dialogKind === 'material'">
          <el-select
            v-model="dialogParentId"
            placeholder="选择一级类目"
            :disabled="dialogIsEdit"
            style="width: 100%"
          >
            <el-option
              v-for="item in engineeringCategories"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="dialogSortOrder" :min="0" style="width: 100%" />
        </el-form-item>
        <el-form-item label="说明（选填）">
          <el-input v-model="dialogDescription" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSubmit">
          {{ dialogIsEdit ? "保存" : "创建" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.category-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.category-guide {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.panel-heading h3,
.category-guide p,
.panel-heading p {
  margin: 0;
}

.panel-heading h3 {
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
  font-weight: 700;
}

.category-guide p,
.panel-heading p {
  margin-top: 5px;
  color: var(--color-text-muted);
  font-size: var(--font-size-body);
  line-height: 1.5;
}

.category-maintenance-grid {
  display: grid;
  grid-template-columns: minmax(280px, 34%) minmax(0, 1fr);
  gap: 16px;
}

.category-panel {
  min-width: 0;
}

.local-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--spacing-card);
}

.panel-heading {
  align-items: flex-start;
}

.category-list {
  display: grid;
  gap: 8px;
}

.engineering-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  min-height: 56px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  color: var(--color-text-primary);
  text-align: left;
  cursor: pointer;
}

.engineering-row:hover,
.engineering-row.active {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.engineering-row strong {
  display: block;
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
}

.engineering-row small {
  display: block;
  margin-top: 3px;
  color: var(--color-text-muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: var(--font-size-caption);
}

.row-count {
  flex: 0 0 auto;
  padding: 3px 7px;
  border-radius: var(--radius-tag);
  color: var(--color-primary);
  background: #fff;
  font-size: var(--font-size-caption);
  font-weight: 700;
}

.panel-foot-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--color-border);
}

/* 仅统一表头风格（灰底/大写），表体单元格保持 Element Plus 默认内边距与垂直对齐，
   不受全局 .data-table 单元格规则影响，保留本页内容区独立风格。 */
:deep(td.el-table__cell) {
  padding: 8px 0;
  vertical-align: middle;
}

@media (max-width: 1100px) {
  .category-maintenance-grid {
    grid-template-columns: 1fr;
  }
}
</style>
