<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { Plus, Search } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  deleteWorkflowDefinition,
  formatDateTime,
  getWorkflowDefinition,
  listWorkflowDefinitions,
  listWorkflowScopeOptions,
  type WorkflowDefinitionList,
  type WorkflowDefinitionListItem,
  type WorkflowRoleOption,
  type WorkflowScopeOption,
} from "../../api/workflow";
import WorkflowInFlightPanel from "./WorkflowInFlightPanel.vue";

const router = useRouter();

const errorMsg = ref("");
const loading = ref(false);
const flowList = ref<WorkflowDefinitionList | null>(null);
const keyword = ref("");
const appliedKeyword = ref("");
// 转交弹窗所需的可选角色与成员，取自默认流程详情
const roles = ref<WorkflowRoleOption[]>([]);

const masterEnabled = computed(() => flowList.value?.master_enabled ?? true);
const defaultItem = computed(() => flowList.value?.items.find((item) => !item.scope) ?? null);
// 默认流程始终置顶；关键词只筛选供应商流程
const rows = computed(() => {
  const items = flowList.value?.items ?? [];
  const word = appliedKeyword.value.trim().toLowerCase();
  const suppliers = items
    .filter((item) => item.scope)
    .filter((item) => !word || (item.scope?.name ?? "").toLowerCase().includes(word));
  return [...items.filter((item) => !item.scope), ...suppliers];
});
const supplierCount = computed(() => (flowList.value?.items ?? []).filter((item) => item.scope).length);

async function loadFlows() {
  loading.value = true;
  errorMsg.value = "";
  try {
    flowList.value = await listWorkflowDefinitions();
    const defaultId = defaultItem.value?.id;
    if (defaultId && roles.value.length === 0) {
      roles.value = (await getWorkflowDefinition(defaultId)).available_roles;
    }
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流程加载失败");
  } finally {
    loading.value = false;
  }
}

function search() {
  appliedKeyword.value = keyword.value;
}

function flowName(item: WorkflowDefinitionListItem) {
  return item.scope?.name ?? "默认流程";
}

function scopeText(item: WorkflowDefinitionListItem) {
  return item.scope ? `${item.scope.name} 提交的批次` : "未配置独立流程的全部提交（含运营方代建）";
}

// 生效状态：默认流程看总开关；供应商流程还受总开关与供应商状态影响
function statusMeta(item: WorkflowDefinitionListItem): { label: string; tone: string } {
  if (!item.scope) {
    return item.enabled ? { label: "已启用", tone: "success" } : { label: "已关闭 · 全部免审", tone: "closed" };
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
          免审总开关：
          <span :class="['status-tag', masterEnabled ? 'success' : 'closed']">
            {{ masterEnabled ? "审批已启用" : "已关闭，全部免审" }}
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
        <div class="heading-text">
          <h2 class="panel-title">产品上架审批流程</h2>
          <p class="panel-subtitle">
            供应商提交的批次优先走该供应商的独立流程，其余提交走默认流程 · 供应商独立流程 {{ supplierCount }} 条
          </p>
        </div>
      </div>
      <el-table
        v-loading="loading"
        :data="rows"
        class="data-table"
        :empty-text="appliedKeyword.trim() ? '没有匹配的供应商流程' : '暂无审批流程'"
        row-key="id"
        data-field="flow-table"
      >
        <el-table-column label="流程" min-width="200">
          <template #default="{ row }">
            <div class="cell-main" data-field="flow-name">
              {{ flowName(row) }}
              <span v-if="!row.scope" class="status-tag processing">默认</span>
            </div>
            <div class="cell-sub">{{ scopeText(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="生效状态" width="160">
          <template #default="{ row }">
            <span :class="['status-tag', statusMeta(row).tone]" data-field="flow-status">{{ statusMeta(row).label }}</span>
          </template>
        </el-table-column>
        <el-table-column label="审核节点" width="110">
          <template #default="{ row }">{{ row.node_count }} 级</template>
        </el-table-column>
        <el-table-column label="在途批次" width="110">
          <template #default="{ row }">{{ row.in_flight_count }}</template>
        </el-table-column>
        <el-table-column label="版本" width="80">
          <template #default="{ row }">v{{ row.version }}</template>
        </el-table-column>
        <el-table-column label="配置提醒" min-width="160">
          <template #default="{ row }">
            <div v-if="row.issues?.length" class="cell-issue" data-field="flow-issues">
              <div v-for="issue in row.issues" :key="issue">{{ issue }}</div>
            </div>
            <span v-else class="cell-sub">—</span>
          </template>
        </el-table-column>
        <el-table-column label="最近更新" width="160">
          <template #default="{ row }"><span class="nowrap">{{ formatDateTime(row.updated_at) }}</span></template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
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
          </template>
        </el-table-column>
      </el-table>
    </section>

    <WorkflowInFlightPanel :roles="roles" @error="errorMsg = $event" @reassigned="loadFlows" />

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
  gap: 4px;
  margin-left: auto;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.heading-text .panel-title {
  margin: 0;
}
.panel-subtitle {
  margin: 4px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.cell-main {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--color-text-heading);
  font-weight: 600;
}
.cell-sub {
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.nowrap {
  white-space: nowrap;
}
.cell-issue {
  font-size: var(--font-size-caption);
  color: var(--color-danger);
}
</style>
