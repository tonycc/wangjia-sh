<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { ArrowLeft, ArrowRight, Delete, Plus, Search } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  formatDateTime,
  getDefaultWorkflowDefinition,
  listInFlightInstances,
  readBatchSummary,
  reassignWorkflowTask,
  SOURCE_KIND_LABELS,
  updateWorkflowDefinition,
  type WorkflowDefinition,
  type WorkflowInstanceSummary,
  type WorkflowRoleOption,
} from "../../api/workflow";

const MAX_NODES = 10;

interface EditableNode {
  key: number;
  name: string;
  approver_role_id: string;
  // 已配置的指定审批人；仅在审核角色未改动时随保存原样提交
  approver_user_ids: string[];
  approver_user_role_id: string;
}

const errorMsg = ref("");
const loading = ref(false);
const saving = ref(false);
const definition = ref<WorkflowDefinition | null>(null);
const enabled = ref(true);
const nodes = ref<EditableNode[]>([]);
let nodeKeySeed = 0;
// 流程图中当前选中的节点（按 key 追踪，移动后仍选中同一节点）
const selectedKey = ref<number | null>(null);
const selectedIndex = computed(() => nodes.value.findIndex((node) => node.key === selectedKey.value));
const selectedNode = computed(() => (selectedIndex.value >= 0 ? nodes.value[selectedIndex.value] : null));

const roleById = computed(() => new Map(
  (definition.value?.available_roles ?? []).map((role) => [role.id, role]),
));
// 供应商角色与无审核权限角色不可选；0 人角色展示但禁用
const roleOptions = computed(() => (definition.value?.available_roles ?? [])
  .filter((role) => role.has_review_permission && !role.is_supplier_role));

function nodeRoleIssue(node: EditableNode): string {
  if (!node.approver_role_id) return "请选择审核角色";
  const role = roleById.value.get(node.approver_role_id);
  if (!role) return "角色已不存在，请重新选择";
  if (role.is_supplier_role) return "供应商角色不能作为审核角色";
  if (!role.has_review_permission) return "该角色缺少产品审核权限";
  if (role.member_count < 1) return "该角色当前 0 名在职成员";
  return "";
}

const validationError = computed(() => {
  if (enabled.value && nodes.value.length === 0) return "启用审批流时至少需要 1 个审核节点";
  for (const [index, node] of nodes.value.entries()) {
    if (!node.name.trim()) return `第 ${index + 1} 级节点名称不能为空`;
    const issue = nodeRoleIssue(node);
    if (issue) return `第 ${index + 1} 级节点：${issue}`;
  }
  return "";
});

const dirty = computed(() => {
  const current = definition.value;
  if (!current) return false;
  if (current.enabled !== enabled.value) return true;
  if (current.nodes.length !== nodes.value.length) return true;
  return current.nodes.some((node, index) => node.name !== nodes.value[index].name.trim()
    || node.approver_role_id !== nodes.value[index].approver_role_id);
});

function applyDefinition(value: WorkflowDefinition) {
  const previousIndex = selectedIndex.value;
  definition.value = value;
  enabled.value = value.enabled;
  nodes.value = value.nodes.map((node) => ({
    key: ++nodeKeySeed,
    name: node.name,
    approver_role_id: node.approver_role_id,
    approver_user_ids: (node.approver_users ?? []).map((user) => user.id),
    approver_user_role_id: node.approver_role_id,
  }));
  // 保存或撤销后尽量停留在原位置的节点上
  const keepIndex = Math.min(Math.max(previousIndex, 0), nodes.value.length - 1);
  selectedKey.value = nodes.value[keepIndex]?.key ?? null;
}

async function loadDefinition() {
  loading.value = true;
  errorMsg.value = "";
  try {
    applyDefinition(await getDefaultWorkflowDefinition());
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流配置加载失败");
  } finally {
    loading.value = false;
  }
}

// 配置框跟随选中节点：水平居中对齐节点并限制在流程图内，小三角指向节点
const EDITOR_MAX_WIDTH = 480;
const CARET_INSET = 20;
const flowTrackRef = ref<HTMLElement | null>(null);
const editorOffset = ref(0);
const caretOffset = ref(CARET_INSET);
let trackObserver: ResizeObserver | null = null;

const editorStyle = computed(() => ({
  marginLeft: `${editorOffset.value}px`,
  "--caret-left": `${caretOffset.value}px`,
}));

function updateEditorPosition() {
  const track = flowTrackRef.value;
  const nodeEl = track?.querySelector<HTMLElement>(`[data-node-key="${selectedKey.value}"]`);
  if (!track || !nodeEl) return;
  const trackRect = track.getBoundingClientRect();
  const nodeRect = nodeEl.getBoundingClientRect();
  const editorWidth = Math.min(EDITOR_MAX_WIDTH, trackRect.width);
  const nodeCenter = nodeRect.left - trackRect.left + nodeRect.width / 2;
  const offset = Math.min(Math.max(nodeCenter - editorWidth / 2, 0), Math.max(trackRect.width - editorWidth, 0));
  editorOffset.value = offset;
  caretOffset.value = Math.min(Math.max(nodeCenter - offset, CARET_INSET), Math.max(editorWidth - CARET_INSET, CARET_INSET));
}

watch(
  () => [enabled.value, selectedKey.value, nodes.value.map((node) => `${node.key}:${node.name}:${node.approver_role_id}`).join("|")],
  () => void nextTick(updateEditorPosition),
);

watch(flowTrackRef, (track) => {
  trackObserver?.disconnect();
  if (track && typeof ResizeObserver !== "undefined") {
    trackObserver = new ResizeObserver(() => updateEditorPosition());
    trackObserver.observe(track);
  }
});

onBeforeUnmount(() => trackObserver?.disconnect());

function selectNode(key: number) {
  selectedKey.value = key;
}

function addNode() {
  if (nodes.value.length >= MAX_NODES) return;
  const node = {
    key: ++nodeKeySeed,
    name: `第${nodes.value.length + 1}级审核`,
    approver_role_id: "",
    approver_user_ids: [],
    approver_user_role_id: "",
  };
  nodes.value.push(node);
  selectedKey.value = node.key;
}

function removeNode(index: number) {
  nodes.value.splice(index, 1);
  const neighbor = nodes.value[Math.min(index, nodes.value.length - 1)];
  selectedKey.value = neighbor?.key ?? null;
}

function moveNode(index: number, offset: -1 | 1) {
  const target = index + offset;
  if (target < 0 || target >= nodes.value.length) return;
  const list = [...nodes.value];
  [list[index], list[target]] = [list[target], list[index]];
  nodes.value = list;
}

function nodeRoleCaption(node: EditableNode) {
  const role = roleById.value.get(node.approver_role_id);
  return role ? `${role.name} · ${role.member_count} 人` : "未选择角色";
}

function roleLabel(role: WorkflowRoleOption) {
  return `${role.name}（${role.member_count} 人）`;
}

function resetChanges() {
  if (definition.value) applyDefinition(definition.value);
}

async function saveDefinition() {
  if (validationError.value) {
    errorMsg.value = validationError.value;
    return;
  }
  const definitionId = definition.value?.id;
  if (!definitionId) return;
  const inFlight = definition.value?.in_flight_count ?? 0;
  const message = !enabled.value
    ? "关闭后新提交的产品批次将自动免审直接上架，确认保存？"
    : inFlight > 0
      ? `当前有 ${inFlight} 个在途批次，保存后它们仍按原版本流程流转，新提交批次使用新流程。确认保存？`
      : "";
  if (message) {
    try {
      await ElMessageBox.confirm(message, "保存审批流", { type: "warning", confirmButtonText: "保存", cancelButtonText: "取消" });
    } catch {
      return;
    }
  }
  saving.value = true;
  errorMsg.value = "";
  try {
    applyDefinition(await updateWorkflowDefinition(definitionId, {
      enabled: enabled.value,
      nodes: nodes.value.map((node) => ({
        name: node.name.trim(),
        approver_role_id: node.approver_role_id,
        approver_user_ids: node.approver_role_id === node.approver_user_role_id ? node.approver_user_ids : [],
      })),
    }));
    ElMessage.success("审批流已保存");
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流保存失败");
  } finally {
    saving.value = false;
  }
}

// ---------------------------------------------------------------------------
// 在途批次监控与转交
// ---------------------------------------------------------------------------
const inFlightItems = ref<WorkflowInstanceSummary[]>([]);
const inFlightTotal = ref(0);
const inFlightLoading = ref(false);
const inFlightKeyword = ref("");
const inFlightPage = ref(1);
const inFlightPageSize = ref(20);

async function loadInFlight() {
  inFlightLoading.value = true;
  try {
    const response = await listInFlightInstances({
      keyword: inFlightKeyword.value.trim(),
      page: inFlightPage.value,
      page_size: inFlightPageSize.value,
    });
    inFlightItems.value = response.items;
    inFlightTotal.value = response.total;
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "在途批次加载失败");
  } finally {
    inFlightLoading.value = false;
  }
}

function searchInFlight() {
  inFlightPage.value = 1;
  void loadInFlight();
}

watch([inFlightPage, inFlightPageSize], () => {
  void loadInFlight();
});

const reassignVisible = ref(false);
const reassignTarget = ref<WorkflowInstanceSummary | null>(null);
const reassignRoleId = ref("");
const reassignComment = ref("");
const reassignError = ref("");
const reassigning = ref(false);

const reassignRoleOptions = computed(() => roleOptions.value
  .filter((role) => role.id !== reassignTarget.value?.current_assignee_role_id));

function openReassign(row: WorkflowInstanceSummary) {
  reassignTarget.value = row;
  reassignRoleId.value = "";
  reassignComment.value = "";
  reassignError.value = "";
  reassignVisible.value = true;
}

async function submitReassign() {
  const target = reassignTarget.value;
  if (!target?.current_task_id) return;
  if (!reassignRoleId.value) {
    reassignError.value = "请选择接收角色";
    return;
  }
  if (!reassignComment.value.trim()) {
    reassignError.value = "请填写转交原因";
    return;
  }
  reassigning.value = true;
  reassignError.value = "";
  try {
    await reassignWorkflowTask(target.current_task_id, {
      assignee_role_id: reassignRoleId.value,
      comment: reassignComment.value.trim(),
    });
    reassignVisible.value = false;
    ElMessage.success("已转交");
    await loadInFlight();
  } catch (error) {
    reassignError.value = getErrorMessage(error, "转交失败");
  } finally {
    reassigning.value = false;
  }
}

function batchNo(row: WorkflowInstanceSummary) {
  return readBatchSummary(row.summary).batch_no ?? "-";
}

function sourceText(row: WorkflowInstanceSummary) {
  const summary = readBatchSummary(row.summary);
  const kind = summary.source_kind ? SOURCE_KIND_LABELS[summary.source_kind] : "";
  return [kind, summary.source_party_name || "运营方自建"].filter(Boolean).join(" · ");
}

onMounted(() => {
  void loadDefinition();
  void loadInFlight();
});
</script>

<template>
  <div class="ops-page workflow-config-page">
    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />

    <section v-loading="loading" class="content-panel">
      <div class="panel-heading">
        <div class="heading-text">
          <h2 class="panel-title">产品上架审批流</h2>
          <p v-if="definition" class="panel-subtitle">
            当前版本 v{{ definition.version }} · 最近更新 {{ formatDateTime(definition.updated_at) }}
            <template v-if="definition.in_flight_count > 0"> · 在途批次 {{ definition.in_flight_count }} 个</template>
          </p>
        </div>
        <div class="panel-actions">
          <el-button :disabled="!dirty || saving" data-action="reset-workflow" @click="resetChanges">撤销修改</el-button>
          <el-button
            type="primary"
            :loading="saving"
            :disabled="!dirty || !!validationError"
            data-action="save-workflow"
            @click="saveDefinition"
          >
            保存配置
          </el-button>
        </div>
      </div>

      <div class="workflow-switch-row">
        <el-switch v-model="enabled" data-field="workflow-enabled" />
        <span class="workflow-switch-text">
          {{ enabled ? "已启用：产品提交后需逐级审核通过才能上架" : "已关闭：新提交的产品批次自动免审直接上架" }}
        </span>
      </div>

      <div class="workflow-flow" data-field="workflow-preview">
        <p class="workflow-flow-hint">
          串行审核（1~{{ MAX_NODES }} 级，同一角色内任一成员通过即流转）<template v-if="enabled">，点击节点可编辑配置</template>
        </p>
        <div ref="flowTrackRef" class="workflow-flow-track">
          <span class="workflow-flow-step is-edge">提交审核</span>
          <template v-if="enabled">
            <template v-for="(node, index) in nodes" :key="node.key">
              <span class="workflow-flow-arrow" aria-hidden="true">→</span>
              <button
                type="button"
                class="workflow-flow-node"
                :class="{
                  'is-selected': node.key === selectedKey,
                  'is-invalid': !node.name.trim() || !!nodeRoleIssue(node),
                }"
                :aria-pressed="node.key === selectedKey"
                data-field="workflow-node"
                data-action="select-node"
                :data-node-key="node.key"
                @click="selectNode(node.key)"
              >
                <span class="workflow-flow-node-title">
                  <span class="workflow-node-index">{{ index + 1 }}</span>
                  {{ node.name.trim() || "未命名节点" }}
                </span>
                <small>{{ nodeRoleCaption(node) }}</small>
              </button>
            </template>
            <template v-if="nodes.length < MAX_NODES">
              <span class="workflow-flow-arrow" aria-hidden="true">→</span>
              <button type="button" class="workflow-flow-add" data-action="add-node" @click="addNode">
                <el-icon><Plus /></el-icon>
                添加节点
              </button>
            </template>
          </template>
          <template v-else>
            <span class="workflow-flow-arrow" aria-hidden="true">→</span>
            <span class="workflow-flow-step is-muted">自动免审</span>
          </template>
          <span class="workflow-flow-arrow" aria-hidden="true">→</span>
          <span class="workflow-flow-step is-edge">上架</span>
        </div>

        <el-form
          v-if="enabled && selectedNode"
          label-position="top"
          class="workflow-node-editor"
          :style="editorStyle"
          data-field="node-editor"
          @submit.prevent
        >
          <div class="workflow-node-editor-header">
            <h3 class="workflow-section-title">第 {{ selectedIndex + 1 }} 级节点配置</h3>
            <div class="workflow-node-actions">
              <el-button
                size="small"
                :icon="ArrowLeft"
                :disabled="selectedIndex === 0"
                data-action="move-prev"
                @click="moveNode(selectedIndex, -1)"
              >
                前移
              </el-button>
              <el-button
                size="small"
                :icon="ArrowRight"
                :disabled="selectedIndex === nodes.length - 1"
                data-action="move-next"
                @click="moveNode(selectedIndex, 1)"
              >
                后移
              </el-button>
              <el-button
                size="small"
                type="danger"
                plain
                :icon="Delete"
                data-action="remove-node"
                @click="removeNode(selectedIndex)"
              >
                删除节点
              </el-button>
            </div>
          </div>
          <div class="workflow-node-fields">
            <el-form-item label="节点名称" :error="selectedNode.name.trim() ? '' : '节点名称不能为空'">
              <el-input v-model="selectedNode.name" maxlength="64" placeholder="如：运营审核" data-field="node-name" />
            </el-form-item>
            <el-form-item
              label="审核角色"
              class="workflow-node-role"
              :error="selectedNode.approver_role_id ? nodeRoleIssue(selectedNode) : ''"
            >
              <el-select
                v-model="selectedNode.approver_role_id"
                placeholder="选择具备产品审核权限的角色"
                filterable
                data-field="node-role"
              >
                <el-option
                  v-for="role in roleOptions"
                  :key="role.id"
                  :label="roleLabel(role)"
                  :value="role.id"
                  :disabled="role.member_count < 1"
                >
                  <span>{{ role.name }}</span>
                  <span class="role-member-count" :class="{ 'is-empty': role.member_count < 1 }">
                    {{ role.member_count }} 人
                  </span>
                </el-option>
              </el-select>
            </el-form-item>
          </div>
        </el-form>
        <el-empty
          v-else-if="enabled && nodes.length === 0"
          description="暂无审核节点，点击流程图中的「添加节点」开始配置"
          :image-size="60"
        />
        <p v-if="validationError && dirty" class="workflow-validation" data-field="workflow-validation">
          {{ validationError }}
        </p>
      </div>
    </section>

    <section class="content-panel">
      <div class="panel-heading">
        <div class="heading-text">
          <h2 class="panel-title">在途批次监控与转交</h2>
          <p class="panel-subtitle">审核角色无人处理时，可将当前节点待办转交给其他具备审核权限的角色</p>
        </div>
      </div>
      <div class="in-flight-toolbar">
        <div class="filter-bar">
        <el-input
          v-model="inFlightKeyword"
          class="keyword-input"
          clearable
          :prefix-icon="Search"
          placeholder="搜索批次名称"
          @keyup.enter="searchInFlight"
          @clear="searchInFlight"
        />
        <el-button @click="searchInFlight">查询</el-button>
        </div>
      </div>
      <el-table
        v-loading="inFlightLoading"
        :data="inFlightItems"
        class="data-table"
        empty-text="暂无在途批次"
        row-key="id"
      >
        <el-table-column label="批次号" width="210">
          <template #default="{ row }"><span class="code-text">{{ batchNo(row) }}</span></template>
        </el-table-column>
        <el-table-column label="批次名称与来源" min-width="220">
          <template #default="{ row }">
            <div class="cell-main">{{ row.title }}</div>
            <div class="cell-sub">{{ sourceText(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="产品数量" width="110">
          <template #default="{ row }">{{ row.counts.total }} 款</template>
        </el-table-column>
        <el-table-column label="当前节点" min-width="200">
          <template #default="{ row }">
            <span class="status-tag processing">节点 {{ row.current_step_order }}/{{ row.total_steps }}</span>
            <div class="cell-sub">{{ row.current_node_name || "-" }} · {{ row.current_assignee_role_name || "-" }}</div>
          </template>
        </el-table-column>
        <el-table-column label="发起人" width="140">
          <template #default="{ row }">{{ row.applicant_name || "-" }}</template>
        </el-table-column>
        <el-table-column label="提交时间" width="160">
          <template #default="{ row }">{{ formatDateTime(row.submitted_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.current_task_id"
              link
              type="primary"
              size="small"
              data-action="reassign"
              @click="openReassign(row)"
            >
              转交
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="inFlightTotal > 0" class="list-pagination">
        <el-pagination
          v-model:current-page="inFlightPage"
          v-model:page-size="inFlightPageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="inFlightTotal"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>

    <el-dialog v-model="reassignVisible" title="转交当前节点待办" width="520px">
      <el-alert v-if="reassignError" :title="reassignError" type="error" show-icon :closable="false" />
      <el-form label-position="top" @submit.prevent>
        <el-form-item label="批次">
          <span>{{ reassignTarget?.title }}（当前：{{ reassignTarget?.current_assignee_role_name || "-" }}）</span>
        </el-form-item>
        <el-form-item label="接收角色" required>
          <el-select v-model="reassignRoleId" placeholder="选择接收角色" filterable data-field="reassign-role">
            <el-option
              v-for="role in reassignRoleOptions"
              :key="role.id"
              :label="roleLabel(role)"
              :value="role.id"
              :disabled="role.member_count < 1"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="转交原因" required>
          <el-input
            v-model="reassignComment"
            type="textarea"
            :rows="3"
            maxlength="1000"
            placeholder="如：原审核人休假，转交运营主管处理"
            data-field="reassign-comment"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reassignVisible = false">取消</el-button>
        <el-button type="primary" :loading="reassigning" data-action="confirm-reassign" @click="submitReassign">确认转交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.heading-text .panel-title {
  margin: 0;
}
.panel-subtitle {
  margin: 4px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.workflow-switch-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: var(--spacing-section);
  font-size: var(--font-size-body);
  color: var(--color-text-primary);
}
.workflow-flow {
  padding: var(--spacing-card);
  background: var(--color-bg-subtle);
  border-radius: var(--radius-card);
}
.workflow-flow-hint {
  margin: 0 0 12px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.workflow-flow-track {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.workflow-flow-step {
  padding: 6px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  font-size: var(--font-size-body);
  color: var(--color-text-heading);
}
.workflow-flow-step.is-edge {
  color: var(--color-primary);
  border-color: var(--color-primary-light);
}
.workflow-flow-step.is-muted {
  color: var(--color-text-muted);
}
.workflow-flow-arrow {
  color: var(--color-text-muted);
}
.workflow-flow-node {
  display: inline-flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 132px;
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  font: inherit;
  font-size: var(--font-size-body);
  color: var(--color-text-heading);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.workflow-flow-node:hover {
  border-color: var(--color-primary);
}
.workflow-flow-node:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}
.workflow-flow-node small {
  padding-left: 26px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.workflow-flow-node.is-invalid {
  border-color: var(--color-danger);
}
.workflow-flow-node.is-selected {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
  box-shadow: 0 0 0 1px var(--color-primary);
}
.workflow-flow-node.is-selected .workflow-node-index {
  background: var(--color-primary);
  color: var(--color-bg-base);
}
.workflow-flow-node.is-selected.is-invalid {
  border-color: var(--color-danger);
  box-shadow: 0 0 0 1px var(--color-danger);
}
.workflow-flow-node-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
}
.workflow-flow-add {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 8px 12px;
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-button);
  background: transparent;
  font: inherit;
  font-size: var(--font-size-body);
  color: var(--color-primary);
  cursor: pointer;
}
.workflow-flow-add:hover {
  border-color: var(--color-primary);
}
.workflow-node-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-size: var(--font-size-caption);
  font-weight: 600;
}
.workflow-node-editor {
  position: relative;
  max-width: 480px;
  margin-top: var(--spacing-section);
  transition: margin-left 0.2s ease;
  padding: var(--spacing-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-base);
}
/* 指向选中节点的小三角：外层描边 + 内层填充 */
.workflow-node-editor::before,
.workflow-node-editor::after {
  content: "";
  position: absolute;
  left: var(--caret-left);
  width: 0;
  height: 0;
  border: 8px solid transparent;
  border-top-width: 0;
  transform: translateX(-50%);
  transition: left 0.2s ease;
}
.workflow-node-editor::before {
  top: -8px;
  border-bottom-color: var(--color-border);
}
.workflow-node-editor::after {
  top: -7px;
  border-bottom-color: var(--color-bg-base);
}
.workflow-node-editor-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.workflow-section-title {
  margin: 0;
  font-size: var(--font-size-body);
  font-weight: 600;
  color: var(--color-text-heading);
}
.workflow-node-actions {
  display: flex;
  gap: 4px;
}
.workflow-node-fields :deep(.el-form-item:last-child) {
  margin-bottom: 0;
}
.workflow-node-role :deep(.el-select) {
  width: 100%;
}
.role-member-count {
  float: right;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}
.role-member-count.is-empty {
  color: var(--color-danger);
}
.workflow-validation {
  margin: 8px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-danger);
}
.in-flight-toolbar {
  margin-bottom: 12px;
}
.keyword-input {
  width: 240px;
}
.cell-main {
  color: var(--color-text-heading);
}
.cell-sub {
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.list-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--spacing-section);
}
</style>
