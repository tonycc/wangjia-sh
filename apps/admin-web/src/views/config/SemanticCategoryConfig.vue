<template>
  <div class="category-panel content-panel">
    <div class="panel-heading">
      <div>
        <div class="panel-title">物品类别</div>
        <div class="status-note">
          3D 家具库的唯一分类目录。系统内置类别不可改；租户自定义类别可在高级设置中关联标准类别。
        </div>
      </div>
    </div>

    <el-alert
      v-if="errorMessage"
      class="load-error"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
    />

    <div class="category-toolbar">
      <el-input
        v-model="keyword"
        clearable
        placeholder="搜索名称或编码"
        style="width: 240px"
      />
      <el-button v-if="canWrite" type="primary" @click="openCreate">
        新建物品类别
      </el-button>
    </div>

    <el-table
      v-loading="loading"
      :data="pagedCategories"
      class="data-table"
      empty-text="暂无语义类别"
    >
      <el-table-column label="名称" min-width="100">
        <template #default="{ row }">
          <div class="category-cell">
            <span class="category-label">{{ row.label }}</span>
            <span v-if="row.aliases.length" class="muted alias-text">
              别名：{{ row.aliases.join("、") }}
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="标准类别">
        <template #default="{ row }">
          <el-tag v-if="row.layout_category" size="small" effect="plain" disable-transitions>
            {{ layoutCategoryLabel(row.layout_category) }}
          </el-tag>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="推荐空间" min-width="220">
        <template #default="{ row }">
          <div v-if="row.recommended_contexts?.length" class="recommendation-cell">
            <el-tag
              v-for="context in row.recommended_contexts"
              :key="`${context.room_type_code}-${context.zone_type_code || 'room'}`"
              size="small"
              effect="plain"
              disable-transitions
            >
              {{ context.room_type_label }}<span v-if="context.zone_type_label"> · {{ context.zone_type_label }}</span>
            </el-tag>
          </div>
          <span v-else class="muted">{{ recommendationStatusLabel(row) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="来源">
        <template #default="{ row }">
          <el-tag
            size="small"
            effect="plain"
            :type="row.custom ? 'warning' : 'info'"
            disable-transitions
          >
            {{ row.custom ? "租户自定义" : "系统内置" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态">
        <template #default="{ row }">
          <span :class="['status-tag', row.enabled ? 'success' : 'closed']">
            {{ row.enabled ? "启用" : "停用" }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="操作">
        <template #default="{ row }">
          <div v-if="row.custom && canWrite" class="action-buttons">
            <el-button link type="primary" size="small" @click="openEdit(row)">
              编辑
            </el-button>
            <el-button
              link
              :type="row.enabled ? 'warning' : 'success'"
              size="small"
              @click="toggleEnabled(row)"
            >
              {{ row.enabled ? "停用" : "启用" }}
            </el-button>
            <el-button link type="danger" size="small" @click="removeCategory(row)">
              删除
            </el-button>
          </div>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
    </el-table>
    <div class="table-footer">
      <span class="footer-total">共 {{ total }} 个类别 · 系统内置类别不可编辑</span>
      <el-pagination
        v-if="total > 0"
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="total"
        background
        layout="total, sizes, prev, pager, next"
        size="small"
      />
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="editingCode ? '编辑物品类别' : '新建物品类别'"
      width="520px"
      destroy-on-close
    >
      <el-form label-position="top">
        <el-alert
          v-if="formError"
          class="form-error"
          :title="formError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-form-item label="显示名称" required>
          <el-input v-model="form.label" placeholder="如 书架" />
        </el-form-item>
        <el-collapse v-model="advancedOpen" class="advanced-settings">
          <el-collapse-item title="高级设置" name="category-advanced">
            <el-form-item label="标准类别关联">
              <el-select v-model="form.layout_category" clearable placeholder="可选：选择标准类别">
                <el-option
                  v-for="item in layoutCategoryOptions"
                  :key="item.code"
                  :label="item.label"
                  :value="item.code"
                />
              </el-select>
              <div class="field-hint">
                可选关联用于场景匹配；清空会显式取消关联，不影响自定义类别的人工维护。
              </div>
            </el-form-item>
          </el-collapse-item>
        </el-collapse>
        <div v-if="!form.layout_category" class="field-hint unmapped-note">
          尚未关联标准类别；类别仍可用于人工资产维护，但不会获得标准类别推荐。
        </div>
        <el-form-item label="别名">
          <el-input v-model="form.aliasesText" placeholder="多个别名用逗号分隔，如 bookcase,置物架" />
          <div class="field-hint">资产创建或查找时，别名可作为类别输入；系统推荐空间仅供只读参考。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveCategory">
          {{ editingCode ? "保存" : "创建" }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ElMessageBox } from "element-plus";
import { computed, reactive, ref } from "vue";
import {
  createSemanticCategory,
  deleteSemanticCategory,
  getDesignAssetSemanticCategories,
  getErrorMessage,
  updateSemanticCategory,
  type DesignAssetSemanticCategory,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { useLocalPagination } from "../../composables/useLocalPagination";
import {
  LAYOUT_CATEGORY_LABELS,
  layoutCategoryDisplayLabel,
} from "../design-assets/semantic-category-labels";

const identity = useIdentityStore();
const canWrite = computed(() => identity.hasPermission("design_asset:write"));

const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const keyword = ref("");
const categories = ref<DesignAssetSemanticCategory[]>([]);
const layoutCategoryOptions = ref<{ code: string; label: string }[]>([]);

const dialogVisible = ref(false);
const editingCode = ref("");
const formError = ref("");
const advancedOpen = ref<string[]>([]);
const form = reactive({
  code: "",
  label: "",
  layout_category: null as string | null,
  aliasesText: "",
});

const LAYOUT_LABELS = LAYOUT_CATEGORY_LABELS;

const filteredCategories = computed(() => {
  const needle = keyword.value.trim().toLowerCase();
  if (!needle) return categories.value;
  return categories.value.filter(
    (item) =>
      item.code.includes(needle) ||
      item.label.toLowerCase().includes(needle) ||
      item.aliases.some((alias) => alias.includes(needle)),
  );
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedCategories,
} = useLocalPagination(filteredCategories, [keyword]);

function layoutCategoryLabel(code: string) {
  return layoutCategoryDisplayLabel(code);
}

function recommendationStatusLabel(row: DesignAssetSemanticCategory) {
  if (row.recommendation_status === "unmapped") return "未关联标准类别，暂无推荐";
  if (row.recommendation_source === "layout_category_mapping") return "沿用标准类别推荐";
  return "暂无空间推荐";
}

async function load() {
  loading.value = true;
  errorMessage.value = "";
  try {
    const catalog = await getDesignAssetSemanticCategories();
    categories.value = catalog.categories;
    const categoryLabels = new Map(catalog.categories.map((item) => [item.code, item.label]));
    layoutCategoryOptions.value = catalog.layout_categories.map((code) => ({
      code,
      label: categoryLabels.get(code) || LAYOUT_LABELS[code] || code,
    }));
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "加载语义类别失败");
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  editingCode.value = "";
  form.code = "";
  form.label = "";
  form.layout_category = null;
  form.aliasesText = "";
  formError.value = "";
  advancedOpen.value = [];
  dialogVisible.value = true;
}

function openEdit(row: DesignAssetSemanticCategory) {
  editingCode.value = row.code;
  form.code = row.code;
  form.label = row.label;
  form.layout_category = row.layout_category;
  form.aliasesText = row.aliases.join(",");
  formError.value = "";
  advancedOpen.value = row.layout_category ? ["category-advanced"] : [];
  dialogVisible.value = true;
}

function parseAliases() {
  return form.aliasesText
    .split(/[,，、]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

async function saveCategory() {
  formError.value = "";
  if (!form.label.trim()) {
    formError.value = "请输入显示名称";
    return;
  }
  saving.value = true;
  try {
    if (editingCode.value) {
      await updateSemanticCategory(editingCode.value, {
        label: form.label.trim(),
        layout_category: form.layout_category,
        aliases: parseAliases(),
      });
    } else {
      await createSemanticCategory({
        code: form.code.trim() || undefined,
        label: form.label.trim(),
        layout_category: form.layout_category,
        aliases: parseAliases(),
      });
    }
    dialogVisible.value = false;
    await load();
  } catch (error) {
    formError.value = getErrorMessage(error, "保存失败");
  } finally {
    saving.value = false;
  }
}

async function toggleEnabled(row: DesignAssetSemanticCategory) {
  try {
    await updateSemanticCategory(row.code, { enabled: !row.enabled });
    await load();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "操作失败");
  }
}

async function removeCategory(row: DesignAssetSemanticCategory) {
  try {
    await ElMessageBox.confirm(
      `确定删除语义类别「${row.label}」吗？已有资产引用时不能删除，可停用以禁止新资产选择。`,
      "删除语义类别",
      { confirmButtonText: "确认删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await deleteSemanticCategory(row.code);
    await load();
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "删除失败");
  }
}

defineExpose({ load });
</script>

<style scoped>
.category-panel {
  width: 100%;
}

.load-error {
  margin-bottom: 14px;
}

.category-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.category-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.category-label {
  font-weight: var(--font-weight-title);
  color: var(--color-text-primary);
}

.alias-text {
  font-size: var(--font-size-caption);
  line-height: 1.5;
  color: var(--color-text-muted);
}

.recommendation-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.advanced-settings {
  margin: 4px 0 12px;
  border-top: 1px solid var(--color-border-light);
  border-bottom: 1px solid var(--color-border-light);
}

.unmapped-note {
  margin: -4px 0 12px;
}

.action-buttons {
  display: inline-flex;
  align-items: center;
  gap: 12px;
}

.field-hint {
  margin-top: 6px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}
</style>
