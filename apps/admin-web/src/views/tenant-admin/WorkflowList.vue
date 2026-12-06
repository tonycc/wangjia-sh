<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { Plus, Search } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  deleteWorkflowDefinition,
  formatDateTime,
  listWorkflowDefinitions,
  listWorkflowScopeOptions,
  type WorkflowDefinitionList,
  type WorkflowDefinitionListItem,
  type WorkflowScopeOption,
} from "../../api/workflow";

const router = useRouter();

const errorMsg = ref("");
const loading = ref(false);
const flowList = ref<WorkflowDefinitionList | null>(null);
const keyword = ref("");
const appliedKeyword = ref("");

const masterEnabled = computed(() => flowList.value?.master_enabled ?? true);
// 默认流程始终置顶；关键词只筛选供应商流程
const rows = computed(() => {
  const items = flowList.value?.items ?? [];
  const word = appliedKeyword.value.trim().toLowerCase();
  const suppliers = items
    .filter((item) => item.scope)
    .filter((item) => !word || (item.scope?.name ?? "").toLowerCase().includes(word));
  return [...items.filter((item) => !item.scope), ...suppliers];
});

async function loadFlows() {
  loading.value = true;
  errorMsg.value = "";
  try {
    flowList.value = await listWorkflowDefinitions();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流程加载失败");
  } finally {
    loading.value = false;
  }
}

function search() {
  appliedKeyword.value = keyword.value;
}

function flowName(item?: WorkflowDefinitionListItem) {
  if (!item) return "—";
  return item.scope?.name ?? "默认流程";
}

function rowClassName({ row }: { row?: WorkflowDefinitionListItem }) {
  return row?.id && !row.scope ? "is-default-row" : "";
}

// 生效状态：正常开启运行的流程统一展示「生效中」，关闭或供应商停用时明确说明原因
function statusMeta(item?: WorkflowDefinitionListItem): { label: string; tone: string } {
  if (!item?.id) return { label: "—", tone: "closed" };
  if (!item.scope) {
    return item.enabled ? { label: "生效中", tone: "success" } : { label: "已关闭 · 全部免审", tone: "closed" };
  }
  if (!masterEnabled.value) return { label: "未生效 · 总开关关闭", tone: "closed" };
  if (item.scope.status !== "active") return { label: "未生效 · 供应商已停用", tone: "pending" };
  return { label: "生效中", tone: "success" };
}

function openFlow(item: WorkflowDefinitionListItem) {
  void router.push(`/supply/settings/workflows/${encodeURIComponent(item.id)}`);
}

async function deleteFlow(item: WorkflowDefinitionListItem) {
  if (!item.scope) return;
  try {
    await ElMessageBox.confirm(
      `删除后「${item.scope.name}」的新提交回到默认流程，在途批次不受影响。确认删除？`,
      "删除供应商流程",
      { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  try {
    flowList.value = await deleteWorkflowDefinition(item.id);
    ElMessage.success("供应商流程已删除");
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "删除流程失败");
  }
}

// ---------------------------------------------------------------------------
// 新建供应商流程：选择供应商后进入配置页草稿，保存后才创建
// ---------------------------------------------------------------------------
const createVisible = ref(false);
const createLoading = ref(false);
const createError = ref("");
const scopeOptions = ref<WorkflowScopeOption[]>([]);
const createScopeId = ref("");
const copyDefaultNodes = ref(true);

async function openCreate() {
  createVisible.value = true;
  createError.value = "";
  createScopeId.value = "";
  copyDefaultNodes.value = true;
  createLoading.value = true;
  try {
    scopeOptions.value = (await listWorkflowScopeOptions()).items;
  } catch (error) {
    createError.value = getErrorMessage(error, "供应商列表加载失败");
  } finally {
    createLoading.value = false;
  }
}

function scopeOptionLabel(option: WorkflowScopeOption) {
  if (option.has_definition) return `${option.name}（已有独立流程）`;
  if (option.status !== "active") return `${option.name}（已停用）`;
  return option.name;
}

function confirmCreate() {
  if (!createScopeId.value) {
    createError.value = "请选择供应商";
    return;
  }
  createVisible.value = false;
  void router.push({
    path: "/supply/settings/workflows/new",
    query: { scope_id: createScopeId.value, copy: copyDefaultNodes.value ? "1" : "0" },
  });
}

onMounted(() => {
  void loadFlows();
});
</script>

<template>
  <div class="ops-page">
    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <section class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          class="keyword-input"
          clearable
          :prefix-icon="Search"
          placeholder="搜索供应商"
          data-field="flow-keyword"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button type="primary" @click="search">查询</el-button>
        <span class="master-switch-text" data-field="master-status">
          <span :class="['status-tag', masterEnabled ? 'success' : 'closed']">
            {{ masterEnabled ? "审批已启用" : "已关闭 · 全部免审" }}
          </span>
        </span>
        <el-button
          type="primary"
          :icon="Plus"
          :disabled="!masterEnabled"
          :title="masterEnabled ? '' : '总开关已关闭，开启默认流程后再新建'"
          data-action="create-flow"
          @click="openCreate"
        >
          新建供应商流程
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <div class="panel-heading">
        <div class="panel-heading-main">
          <h2 class="panel-title">产品上架审批流程</h2>
          <span class="tab-count">{{ rows.length }}</span>
        </div>
      </div>
      <el-table
        v-loading="loading"
        :data="rows"
        class="data-table workflow-flow-table"
        :row-class-name="rowClassName"
        :empty-text="appliedKeyword.trim() ? '没有匹配的供应商流程' : '暂无审批流程'"
        row-key="id"
        style="width: 100%"
        data-field="flow-table"
      >
        <el-table-column label="流程名称" min-width="220">
          <template #default="{ row }">
            <div class="cell-main" data-field="flow-name">
              <span class="flow-name-text">{{ flowName(row) }}</span>
              <span v-if="!row.scope" class="status-tag processing">默认</span>
              <span v-else class="scope-tag">供应商专属</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="生效状态" width="180">
          <template #default="{ row }">
            <span :class="['status-tag', statusMeta(row).tone]" data-field="flow-status">
              {{ statusMeta(row).label }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="审核节点" width="100" align="center">
          <template #default="{ row }">{{ row.node_count }} 级</template>
        </el-table-column>
        <el-table-column label="在途批次" width="100" align="center">
          <template #default="{ row }">{{ row.in_flight_count }}</template>
        </el-table-column>
        <el-table-column label="版本" width="84" align="center">
          <template #default="{ row }"><span class="code-text">v{{ row.version }}</span></template>
        </el-table-column>
        <el-table-column label="配置提醒" min-width="240">
          <template #default="{ row }">
            <div v-if="row.issues?.length" class="cell-issue" data-field="flow-issues">
              <div v-for="issue in row.issues" :key="issue">{{ issue }}</div>
            </div>
            <span v-else class="cell-empty">—</span>
          </template>
        </el-table-column>
        <el-table-column label="最近更新" width="168">
          <template #default="{ row }">
            <span class="nowrap cell-time">{{ formatDateTime(row.updated_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <div class="row-actions">
              <el-button link type="primary" size="small" data-action="edit-flow" @click="openFlow(row)">配置</el-button>
              <el-button
                v-if="row.scope"
                link
                type="danger"
                size="small"
                data-action="delete-flow"
                @click="deleteFlow(row)"
              >
                删除
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="createVisible" title="新建供应商流程" width="480px">
      <el-alert v-if="createError" :title="createError" type="error" show-icon :closable="false" />
      <el-form v-loading="createLoading" label-position="top" @submit.prevent>
        <el-form-item label="供应商" required>
          <el-select v-model="createScopeId" placeholder="选择产品供应商" filterable data-field="create-scope">
            <el-option
              v-for="option in scopeOptions"
              :key="option.id"
              :label="scopeOptionLabel(option)"
              :value="option.id"
              :disabled="option.has_definition || option.status !== 'active'"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="copyDefaultNodes" data-field="create-copy-default">复制默认流程的节点</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createLoading" data-action="confirm-create" @click="confirmCreate">下一步</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.keyword-input {
  width: 240px;
}
.master-switch-text {
  display: inline-flex;
  align-items: center;
  margin-left: auto;
}
.panel-heading-main {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.panel-heading-main .panel-title {
  margin: 0;
}
.workflow-flow-table :deep(.el-table__cell) {
  padding: 12px 12px;
  vertical-align: middle;
}
.workflow-flow-table :deep(.el-table__cell .cell) {
  padding: 0 6px;
}
.workflow-flow-table :deep(.is-default-row td) {
  background: var(--color-bg-page);
}
.workflow-flow-table :deep(.status-tag) {
  white-space: nowrap;
}
.cell-main {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  color: var(--color-text-heading);
  font-weight: 600;
}
.flow-name-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.scope-tag {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: var(--radius-tag);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--font-size-badge);
  font-weight: 500;
  line-height: 1.4;
  white-space: nowrap;
}
.cell-empty,
.cell-time {
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.nowrap {
  white-space: nowrap;
}
.cell-issue {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-danger);
  line-height: 1.45;
}
.row-actions {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
}
.row-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}
</style>
