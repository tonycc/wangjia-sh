<template>
  <div class="category-panel content-panel">
    <div class="panel-heading">
      <div>
        <div class="panel-title">语义类别</div>
        <div class="status-note">
          设计资产的分类目录。全局类别内置不可改；可新增自定义类别并绑定布局类别以参与场景匹配。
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
        新建语义类别
      </el-button>
    </div>

    <el-table
      v-loading="loading"
      :data="filteredCategories"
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
      <el-table-column label="布局类别">
        <template #default="{ row }">
          <el-tag v-if="row.layout_category" size="small" effect="plain" disable-transitions>
            {{ layoutCategoryLabel(row.layout_category) }}
          </el-tag>
          <span v-else class="muted">—</span>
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
            {{ row.custom ? "自定义" : "全局" }}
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
      <span class="footer-total">共 {{ categories.length }} 个类别 · 全局类别不可编辑</span>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="editingCode ? '编辑语义类别' : '新建语义类别'"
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
        <el-form-item label="布局类别">
          <el-select v-model="form.layout_category" clearable placeholder="选择布局类别（用于场景匹配）">
            <el-option
              v-for="item in layoutCategoryOptions"
              :key="item.code"
              :label="item.label"
              :value="item.code"
            />
          </el-select>
          <div class="field-hint">
            决定该类别在场景中按哪种家具匹配；不选则只能按名称精确匹配。
          </div>
        </el-form-item>
        <el-form-item label="别名">
          <el-input v-model="form.aliasesText" placeholder="多个别名用逗号分隔，如 bookcase,置物架" />
          <div class="field-hint">资产创建或名称匹配时，别名等价于类别编码。</div>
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
const form = reactive({
  code: "",
  label: "",
  layout_category: null as string | null,
  aliasesText: "",
});

const LAYOUT_LABELS: Record<string, string> = {
  sofa: "沙发",
  chair: "座椅（椅/凳/单人沙发椅）",
  coffee_table: "茶几",
  table: "桌台（书桌/边几/工作台）",
  tv_stand: "矮柜（电视柜/斗柜/地柜）",
  bed: "床",
  nightstand: "床头几（床头柜/床边几）",
  wardrobe: "高柜（衣柜/到顶柜）",
  dining: "餐桌椅",
  sideboard: "储物柜（餐边柜/鞋柜/斗柜/置物柜）",
  vanity: "浴室柜",
  lighting: "灯具/照明（各类灯）",
  toilet: "马桶/洁具（卫浴洁具）",
};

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

function layoutCategoryLabel(code: string) {
  return LAYOUT_LABELS[code] || code;
}

async function load() {
  loading.value = true;
  errorMessage.value = "";
  try {
    const catalog = await getDesignAssetSemanticCategories();
    categories.value = catalog.categories;
    layoutCategoryOptions.value = catalog.layout_categories.map((code) => ({
      code,
      label: LAYOUT_LABELS[code] || code,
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
  dialogVisible.value = true;
}

function openEdit(row: DesignAssetSemanticCategory) {
  editingCode.value = row.code;
  form.code = row.code;
  form.label = row.label;
  form.layout_category = row.layout_category;
  form.aliasesText = row.aliases.join(",");
  formError.value = "";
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
