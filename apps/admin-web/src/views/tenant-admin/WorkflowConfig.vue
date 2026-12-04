<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { ArrowLeft, ArrowRight, Delete, Plus, Search } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  assigneeCaption,
  createWorkflowDefinition,
  designatedText,
  deleteWorkflowDefinition,
  formatDateTime,
  getWorkflowDefinition,
  listInFlightInstances,
  listWorkflowDefinitions,
  listWorkflowScopeOptions,
  PRODUCT_LISTING_BIZ_TYPE,
  readBatchSummary,
  reassignWorkflowTask,
  SOURCE_KIND_LABELS,
  updateWorkflowDefinition,
  type WorkflowDefinition,
  type WorkflowDefinitionList,
  type WorkflowDefinitionListItem,
  type WorkflowInstanceSummary,
  type WorkflowRoleOption,
  type WorkflowScopeOption,
} from "../../api/workflow";

const MAX_NODES = 10;
const MAX_NODE_APPROVERS = 20;
// 新建供应商流程尚未保存时的占位 ID
const DRAFT_ID = "__draft__";

interface EditableNode {
  key: number;
  name: string;
  approver_role_id: string;
  approver_user_ids: string[];
}

const errorMsg = ref("");
const loading = ref(false);
const saving = ref(false);

// ---------------------------------------------------------------------------
// 流程列表：默认流程置顶，其下为供应商独立流程
// ---------------------------------------------------------------------------
const flowList = ref<WorkflowDefinitionList | null>(null);
const flowKeyword = ref("");
const selectedFlowId = ref("");
const masterEnabled = computed(() => flowList.value?.master_enabled ?? true);
const defaultFlowItem = computed(() => flowList.value?.items.find((item) => !item.scope) ?? null);
const supplierFlowItems = computed(() => {
  const keyword = flowKeyword.value.trim().toLowerCase();
  return (flowList.value?.items ?? [])
    .filter((item) => item.scope)
    .filter((item) => !keyword || (item.scope?.name ?? "").toLowerCase().includes(keyword));
});

const definition = ref<WorkflowDefinition | null>(null);
const enabled = ref(true);
const nodes = ref<EditableNode[]>([]);
let nodeKeySeed = 0;
// 流程图中当前选中的节点（按 key 追踪，移动后仍选中同一节点）
const selectedKey = ref<number | null>(null);
const selectedIndex = computed(() => nodes.value.findIndex((node) => node.key === selectedKey.value));
const selectedNode = computed(() => (selectedIndex.value >= 0 ? nodes.value[selectedIndex.value] : null));

const isDraft = computed(() => definition.value?.id === DRAFT_ID);
const isDefaultFlow = computed(() => !!definition.value && !definition.value.scope);
// 总开关关闭时供应商流程不生效，只读展示
const readOnly = computed(() => !isDefaultFlow.value && !masterEnabled.value);
// 默认流程看自身开关；供应商流程始终按节点流转
const flowActive = computed(() => (isDefaultFlow.value ? enabled.value : true));
const editable = computed(() => flowActive.value && !readOnly.value);

const roleById = computed(() => new Map(
  (definition.value?.available_roles ?? []).map((role) => [role.id, role]),
));
// 供应商角色与无审核权限角色不可选；0 人角色展示但禁用
const roleOptions = computed(() => (definition.value?.available_roles ?? [])
  .filter((role) => role.has_review_permission && !role.is_supplier_role));

// 已失效（离职、停用或被移出角色）的指定人员名称，用于红色标签展示
const userNames = ref(new Map<string, string>());

function roleMemberIds(roleId: string) {
  return new Set((roleById.value.get(roleId)?.members ?? []).map((member) => member.id));
}

function userName(userId: string) {
  for (const role of definition.value?.available_roles ?? []) {
    const member = role.members?.find((item) => item.id === userId);
    if (member) return member.name;
  }
  return userNames.value.get(userId) ?? userId;
}

function validUserIds(node: EditableNode) {
  const members = roleMemberIds(node.approver_role_id);
  return node.approver_user_ids.filter((id) => members.has(id));
}

function invalidUserIds(node: EditableNode) {
  const members = roleMemberIds(node.approver_role_id);
  return node.approver_user_ids.filter((id) => !members.has(id));
}

function nodeRoleIssue(node: EditableNode): string {
  if (!node.approver_role_id) return "请选择审核角色";
  const role = roleById.value.get(node.approver_role_id);
  if (!role) return "角色已不存在，请重新选择";
  if (role.is_supplier_role) return "供应商角色不能作为审核角色";
  if (!role.has_review_permission) return "该角色缺少产品审核权限";
  if (role.member_count < 1) return "该角色当前 0 名在职成员";
  return "";
}

function nodeIssue(node: EditableNode): string {
  const roleIssue = nodeRoleIssue(node);
  if (roleIssue) return roleIssue;
  if (invalidUserIds(node).length) return "存在已失效的审核人员，请移除";
  if (node.approver_user_ids.length > MAX_NODE_APPROVERS) return `审核人员最多 ${MAX_NODE_APPROVERS} 人`;
  return "";
}

const validationError = computed(() => {
  if (flowActive.value && nodes.value.length === 0) {
    return isDefaultFlow.value ? "启用审批流时至少需要 1 个审核节点" : "供应商流程至少需要 1 个审核节点";
  }
  for (const [index, node] of nodes.value.entries()) {
    if (!node.name.trim()) return `第 ${index + 1} 级节点名称不能为空`;
    const issue = nodeIssue(node);
    if (issue) return `第 ${index + 1} 级节点：${issue}`;
  }
  return "";
});

const dirty = computed(() => {
  const current = definition.value;
  if (!current) return false;
  if (isDraft.value) return true;
  if (current.enabled !== enabled.value) return true;
  if (current.nodes.length !== nodes.value.length) return true;
  return current.nodes.some((node, index) => {
    const edited = nodes.value[index];
    const savedUsers = (node.approver_users ?? []).map((user) => user.id);
    return node.name !== edited.name.trim()
      || node.approver_role_id !== edited.approver_role_id
      || savedUsers.join(",") !== edited.approver_user_ids.join(",");
  });
});

function toEditableNodes(value: WorkflowDefinition["nodes"], keepInvalidUsers = true): EditableNode[] {
  return value.map((node) => ({
    key: ++nodeKeySeed,
    name: node.name,
    approver_role_id: node.approver_role_id,
    approver_user_ids: (node.approver_users ?? [])
      .filter((user) => keepInvalidUsers || user.valid)
      .map((user) => user.id),
  }));
}

function rememberUserNames(value: WorkflowDefinition) {
  const names = new Map(userNames.value);
  for (const node of value.nodes) {
    for (const user of node.approver_users ?? []) names.set(user.id, user.name);
  }
  userNames.value = names;
}

function applyDefinition(value: WorkflowDefinition, keepPosition = true) {
  const previousIndex = keepPosition ? selectedIndex.value : 0;
  definition.value = value;
  enabled.value = value.enabled;
  rememberUserNames(value);
  nodes.value = toEditableNodes(value.nodes);
  // 保存或撤销后尽量停留在原位置的节点上
  const keepIndex = Math.min(Math.max(previousIndex, 0), nodes.value.length - 1);
  selectedKey.value = nodes.value[keepIndex]?.key ?? null;
}

async function loadFlows(preferId?: string) {
  loading.value = true;
  errorMsg.value = "";
  try {
    const list = await listWorkflowDefinitions();
    flowList.value = list;
    const target = list.items.find((item) => item.id === preferId)
      ?? list.items.find((item) => !item.scope)
      ?? list.items[0];
    if (target) await openFlow(target.id);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流配置加载失败");
  } finally {
    loading.value = false;
  }
}

async function openFlow(definitionId: string) {
  const value = await getWorkflowDefinition(definitionId);
  selectedFlowId.value = definitionId;
  applyDefinition(value, false);
}

async function confirmDiscard() {
  if (!dirty.value) return true;
  try {
    await ElMessageBox.confirm("当前流程有未保存的修改，切换后将丢失。确认切换？", "切换流程", {
      type: "warning",
      confirmButtonText: "放弃修改",
      cancelButtonText: "取消",
    });
    return true;
  } catch {
    return false;
  }
}

async function selectFlow(item: WorkflowDefinitionListItem) {
  if (item.id === selectedFlowId.value) return;
  if (!(await confirmDiscard())) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    await openFlow(item.id);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流加载失败");
  } finally {
    loading.value = false;
  }
}

function flowName(item: WorkflowDefinitionListItem) {
  return item.scope?.name ?? "默认流程";
}

function flowMeta(item: WorkflowDefinitionListItem) {
  if (!item.scope && !item.enabled) return `已关闭 · 在途 ${item.in_flight_count}`;
  return `${item.node_count} 级 · 在途 ${item.in_flight_count}`;
}

const panelTitle = computed(() => {
  const scope = definition.value?.scope;
  return scope ? `${scope.name} · 独立审批流` : "默认审批流";
});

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
  () => [
    flowActive.value,
    selectedKey.value,
    nodes.value.map((node) => `${node.key}:${node.name}:${node.approver_role_id}:${node.approver_user_ids.join(",")}`).join("|"),
  ],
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
  const node: EditableNode = {
    key: ++nodeKeySeed,
    name: `第${nodes.value.length + 1}级审核`,
    approver_role_id: "",
    approver_user_ids: [],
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

// 切换角色时清空已选人员：人员必须属于所选角色
function changeNodeRole(node: EditableNode, roleId: string) {
  if (node.approver_role_id === roleId) return;
  node.approver_role_id = roleId;
  node.approver_user_ids = [];
}

function setNodeUsers(node: EditableNode, userIds: string[]) {
  node.approver_user_ids = [...invalidUserIds(node), ...userIds];
}

function removeNodeUser(node: EditableNode, userId: string) {
  node.approver_user_ids = node.approver_user_ids.filter((id) => id !== userId);
}

function nodeRoleCaption(node: EditableNode) {
  const role = roleById.value.get(node.approver_role_id);
  if (!role) return "未选择角色";
  const designated = designatedText(node.approver_user_ids.map(userName));
  return `${role.name} · ${designated || `全部 ${role.member_count} 人`}`;
}

function roleLabel(role: WorkflowRoleOption) {
  return `${role.name}（${role.member_count} 人）`;
}

function resetChanges() {
  if (definition.value) applyDefinition(definition.value);
}

function nodesPayload() {
  return nodes.value.map((node) => ({
    name: node.name.trim(),
    approver_role_id: node.approver_role_id,
    approver_user_ids: [...node.approver_user_ids],
  }));
}

async function saveDefinition() {
  if (validationError.value) {
    errorMsg.value = validationError.value;
    return;
  }
  const current = definition.value;
  if (!current) return;
  const inFlight = current.in_flight_count ?? 0;
  const message = isDefaultFlow.value && !enabled.value
    ? "关闭后全部新提交（含供应商独立流程）将自动免审直接上架，确认保存？"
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
    if (isDraft.value && current.scope) {
      const created = await createWorkflowDefinition({
        biz_type: PRODUCT_LISTING_BIZ_TYPE,
        scope_type: "brand_party",
        scope_id: current.scope.id,
        nodes: nodesPayload(),
      });
      selectedFlowId.value = created.id;
      applyDefinition(created);
      flowList.value = await listWorkflowDefinitions();
      ElMessage.success("供应商审批流已创建");
      return;
    }
    const saved = await updateWorkflowDefinition(current.id, {
      ...(isDefaultFlow.value ? { enabled: enabled.value } : {}),
      nodes: nodesPayload(),
    });
    applyDefinition(saved);
    flowList.value = await listWorkflowDefinitions();
    ElMessage.success("审批流已保存");
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流保存失败");
  } finally {
    saving.value = false;
  }
}

// ---------------------------------------------------------------------------
// 新建与删除供应商流程
// ---------------------------------------------------------------------------
const createVisible = ref(false);
const createLoading = ref(false);
const createError = ref("");
const scopeOptions = ref<WorkflowScopeOption[]>([]);
const createScopeId = ref("");
const copyDefaultNodes = ref(true);

async function openCreate() {
  if (!(await confirmDiscard())) return;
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

async function confirmCreate() {
  const option = scopeOptions.value.find((item) => item.id === createScopeId.value);
  if (!option) {
    createError.value = "请选择供应商";
    return;
  }
  const defaultId = defaultFlowItem.value?.id;
  if (!defaultId) return;
  createLoading.value = true;
  createError.value = "";
  try {
    // 复制默认流程时以最新保存版本为准，并只保留仍有效的指定人员
    const base = await getWorkflowDefinition(defaultId);
    const draft: WorkflowDefinition = {
      ...base,
      id: DRAFT_ID,
      version: 0,
      enabled: true,
      scope: { type: "brand_party", id: option.id, name: option.name, status: option.status },
      nodes: copyDefaultNodes.value ? base.nodes : [],
      in_flight_count: 0,
      updated_at: null,
    };
    definition.value = draft;
    enabled.value = true;
    rememberUserNames(base);
    nodes.value = toEditableNodes(draft.nodes, false);
    selectedKey.value = nodes.value[0]?.key ?? null;
    selectedFlowId.value = DRAFT_ID;
    createVisible.value = false;
  } catch (error) {
    createError.value = getErrorMessage(error, "默认流程加载失败");
  } finally {
    createLoading.value = false;
  }
}

async function cancelDraft() {
  const defaultId = defaultFlowItem.value?.id;
  if (!defaultId) return;
  try {
    await ElMessageBox.confirm("放弃新建该供应商流程？", "放弃新建", {
      type: "warning",
      confirmButtonText: "放弃",
      cancelButtonText: "继续编辑",
    });
  } catch {
    return;
  }
  await openFlow(defaultId);
}

async function deleteFlow() {
  const current = definition.value;
  if (!current?.scope || isDraft.value) return;
  try {
    await ElMessageBox.confirm(
      `删除后「${current.scope.name}」的新提交回到默认流程，在途批次不受影响。确认删除？`,
      "删除供应商流程",
      { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  saving.value = true;
  errorMsg.value = "";
  try {
    flowList.value = await deleteWorkflowDefinition(current.id);
    ElMessage.success("供应商流程已删除");
    const defaultId = defaultFlowItem.value?.id;
    if (defaultId) await openFlow(defaultId);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "删除流程失败");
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
const reassignUserIds = ref<string[]>([]);
const reassignComment = ref("");
const reassignError = ref("");
const reassigning = ref(false);

const reassignMembers = computed(() => roleById.value.get(reassignRoleId.value)?.members ?? []);

watch(reassignRoleId, () => {
  reassignUserIds.value = [];
});

function openReassign(row: WorkflowInstanceSummary) {
  reassignTarget.value = row;
  reassignRoleId.value = "";
  reassignUserIds.value = [];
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
      assignee_user_ids: [...reassignUserIds.value],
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

function currentAssigneeText(row: WorkflowInstanceSummary) {
  return assigneeCaption(row.current_assignee_role_name, row.assignee_mode, row.current_assignee_user_names);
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
  void loadFlows();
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
          <p class="panel-subtitle">
            供应商提交的批次优先走该供应商的独立流程，其余提交（含运营方代建）走默认流程
          </p>
        </div>
      </div>

      <div class="workflow-layout">
        <aside class="workflow-flow-list" data-field="flow-list">
          <div class="workflow-flow-list-tools">
            <el-input
              v-model="flowKeyword"
              clearable
              size="small"
              :prefix-icon="Search"
              placeholder="搜索供应商"
              data-field="flow-keyword"
            />
            <el-button
              size="small"
              type="primary"
              plain
              :icon="Plus"
              :disabled="!masterEnabled"
              :title="masterEnabled ? '' : '总开关已关闭，开启默认流程后再新建'"
              data-action="create-flow"
              @click="openCreate"
            >
              新建供应商流程
            </el-button>
          </div>
          <button
            v-if="defaultFlowItem"
            type="button"
            class="workflow-flow-item"
            :class="{ 'is-active': selectedFlowId === defaultFlowItem.id, 'has-issue': defaultFlowItem.issues?.length }"
            data-field="flow-item"
            :data-flow-id="defaultFlowItem.id"
            @click="selectFlow(defaultFlowItem)"
          >
            <span class="workflow-flow-item-name">默认流程</span>
            <small>{{ flowMeta(defaultFlowItem) }}</small>
            <small v-if="defaultFlowItem.issues?.length" class="workflow-flow-item-issue">{{ defaultFlowItem.issues?.join("；") }}</small>
          </button>
          <p class="workflow-flow-group">供应商独立流程</p>
          <button
            v-if="isDraft && definition?.scope"
            type="button"
            class="workflow-flow-item is-active"
            data-field="flow-item-draft"
          >
            <span class="workflow-flow-item-name">{{ definition.scope.name }}</span>
            <small>新建中，未保存</small>
          </button>
          <button
            v-for="item in supplierFlowItems"
            :key="item.id"
            type="button"
            class="workflow-flow-item"
            :class="{ 'is-active': selectedFlowId === item.id, 'has-issue': item.issues?.length }"
            :title="item.issues?.join('；')"
            data-field="flow-item"
            :data-flow-id="item.id"
            @click="selectFlow(item)"
          >
            <span class="workflow-flow-item-name">
              {{ flowName(item) }}
              <span v-if="item.scope?.status !== 'active'" class="status-tag closed">已停用</span>
            </span>
            <small>{{ flowMeta(item) }}</small>
            <small v-if="item.issues?.length" class="workflow-flow-item-issue">{{ item.issues?.join("；") }}</small>
          </button>
          <p v-if="supplierFlowItems.length === 0 && !isDraft" class="workflow-flow-empty">
            {{ flowKeyword.trim() ? "没有匹配的供应商流程" : "暂无供应商独立流程" }}
          </p>
        </aside>

        <div v-if="definition" class="workflow-editor">
          <div class="workflow-editor-heading">
            <div class="heading-text">
              <h3 class="workflow-editor-title" data-field="flow-title">{{ panelTitle }}</h3>
              <p class="panel-subtitle">
                <template v-if="isDraft">新建流程，保存后生效</template>
                <template v-else>
                  当前版本 v{{ definition.version }} · 最近更新 {{ formatDateTime(definition.updated_at) }}
                  <template v-if="definition.in_flight_count > 0"> · 在途批次 {{ definition.in_flight_count }} 个</template>
                </template>
              </p>
            </div>
            <div class="panel-actions">
              <el-button v-if="isDraft" :disabled="saving" data-action="cancel-draft" @click="cancelDraft">放弃新建</el-button>
              <el-button
                v-else-if="definition.scope"
                type="danger"
                plain
                :disabled="saving"
                data-action="delete-flow"
                @click="deleteFlow"
              >
                删除流程
              </el-button>
              <el-button v-if="!isDraft" :disabled="!dirty || saving" data-action="reset-workflow" @click="resetChanges">撤销修改</el-button>
              <el-button
                type="primary"
                :loading="saving"
                :disabled="!dirty || !!validationError || readOnly"
                data-action="save-workflow"
                @click="saveDefinition"
              >
                保存配置
              </el-button>
            </div>
          </div>

          <div v-if="isDefaultFlow" class="workflow-switch-row">
            <el-switch v-model="enabled" data-field="workflow-enabled" />
            <span class="workflow-switch-text">
              {{ enabled
                ? "启用审批流（关闭后全部提交自动免审上架，含供应商独立流程）"
                : "已关闭：全部新提交（含供应商独立流程）自动免审直接上架" }}
            </span>
          </div>
          <el-alert
            v-else-if="readOnly"
            title="总开关已关闭，当前全部免审；供应商流程配置保留但不生效"
            type="warning"
            show-icon
            :closable="false"
            class="workflow-readonly-alert"
            data-field="flow-readonly"
          />
          <el-alert
            v-else-if="definition.scope && definition.scope.status !== 'active'"
            title="供应商已停用，该流程暂不参与匹配；供应商恢复后自动生效"
            type="warning"
            show-icon
            :closable="false"
            class="workflow-readonly-alert"
          />

          <div class="workflow-flow" data-field="workflow-preview">
            <p class="workflow-flow-hint">
              串行审核（1~{{ MAX_NODES }} 级，同级任一审核人通过即流转）<template v-if="editable">，点击节点可编辑配置</template>
            </p>
            <div ref="flowTrackRef" class="workflow-flow-track">
              <span class="workflow-flow-step is-edge">提交审核</span>
              <template v-if="flowActive">
                <template v-for="(node, index) in nodes" :key="node.key">
                  <span class="workflow-flow-arrow" aria-hidden="true">→</span>
                  <button
                    type="button"
                    class="workflow-flow-node"
                    :class="{
                      'is-selected': editable && node.key === selectedKey,
                      'is-invalid': !node.name.trim() || !!nodeIssue(node),
                    }"
                    :aria-pressed="node.key === selectedKey"
                    :disabled="!editable"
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
                <template v-if="editable && nodes.length < MAX_NODES">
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
              v-if="editable && selectedNode"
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
                    :model-value="selectedNode.approver_role_id"
                    placeholder="选择具备产品审核权限的角色"
                    filterable
                    data-field="node-role"
                    @update:model-value="changeNodeRole(selectedNode, $event)"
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
                <el-form-item
                  label="审核人员"
                  class="workflow-node-role"
                  :error="invalidUserIds(selectedNode).length ? '已失效的人员不能审批，请移除后保存' : ''"
                >
                  <el-select
                    :model-value="validUserIds(selectedNode)"
                    multiple
                    filterable
                    collapse-tags
                    collapse-tags-tooltip
                    :max-collapse-tags="3"
                    :multiple-limit="MAX_NODE_APPROVERS"
                    :disabled="!selectedNode.approver_role_id"
                    :placeholder="selectedNode.approver_role_id ? '不选则该角色全部成员可审批' : '请先选择审核角色'"
                    data-field="node-users"
                    @update:model-value="setNodeUsers(selectedNode, $event)"
                  >
                    <el-option
                      v-for="member in roleById.get(selectedNode.approver_role_id)?.members ?? []"
                      :key="member.id"
                      :label="member.name"
                      :value="member.id"
                    />
                  </el-select>
                  <div v-if="invalidUserIds(selectedNode).length" class="workflow-invalid-users" data-field="node-invalid-users">
                    <el-tag
                      v-for="userId in invalidUserIds(selectedNode)"
                      :key="userId"
                      type="danger"
                      closable
                      size="small"
                      @close="removeNodeUser(selectedNode, userId)"
                    >
                      {{ userName(userId) }}（已失效）
                    </el-tag>
                  </div>
                </el-form-item>
              </div>
            </el-form>
            <el-empty
              v-else-if="editable && nodes.length === 0"
              description="暂无审核节点，点击流程图中的「添加节点」开始配置"
              :image-size="60"
            />
            <p v-if="validationError && dirty" class="workflow-validation" data-field="workflow-validation">
              {{ validationError }}
            </p>
          </div>
        </div>
      </div>
    </section>

    <section class="content-panel">
      <div class="panel-heading">
        <div class="heading-text">
          <h2 class="panel-title">在途批次监控与转交</h2>
          <p class="panel-subtitle">审核人无人处理时，可将当前节点待办转交给其他角色或同角色内的指定人员</p>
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
        <el-table-column label="适用流程" min-width="140">
          <template #default="{ row }">{{ row.definition_scope_name || "默认流程" }}</template>
        </el-table-column>
        <el-table-column label="产品数量" width="110">
          <template #default="{ row }">{{ row.counts.total }} 款</template>
        </el-table-column>
        <el-table-column label="当前节点" min-width="200">
          <template #default="{ row }">
            <span class="status-tag processing">节点 {{ row.current_step_order }}/{{ row.total_steps }}</span>
            <div class="cell-sub">{{ row.current_node_name || "-" }} · {{ currentAssigneeText(row) }}</div>
            <div v-if="row.assignee_mode === 'fallback'" class="cell-sub is-danger" data-field="assignee-fallback">
              指定人员已失效，已放开给整个角色
            </div>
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
          <span>{{ reassignTarget?.title }}（当前：{{ reassignTarget ? currentAssigneeText(reassignTarget) : "-" }}）</span>
        </el-form-item>
        <el-form-item label="接收角色" required>
          <el-select v-model="reassignRoleId" placeholder="选择接收角色" filterable data-field="reassign-role">
            <el-option
              v-for="role in roleOptions"
              :key="role.id"
              :label="roleLabel(role)"
              :value="role.id"
              :disabled="role.member_count < 1"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="指定人员">
          <el-select
            v-model="reassignUserIds"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            :max-collapse-tags="3"
            :multiple-limit="MAX_NODE_APPROVERS"
            :disabled="!reassignRoleId"
            :placeholder="reassignRoleId ? '不选则该角色全部成员可审批' : '请先选择接收角色'"
            data-field="reassign-users"
          >
            <el-option v-for="member in reassignMembers" :key="member.id" :label="member.name" :value="member.id" />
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
        <el-button type="primary" :loading="createLoading" data-action="confirm-create" @click="confirmCreate">确认</el-button>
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
.workflow-layout {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: var(--spacing-section);
  align-items: start;
}
.workflow-flow-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-right: var(--spacing-section);
  border-right: 1px solid var(--color-border);
}
.workflow-flow-list-tools {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 4px;
}
.workflow-flow-list-tools .el-button {
  margin-left: 0;
}
.workflow-flow-group {
  margin: 8px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.workflow-flow-item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: var(--radius-button);
  background: transparent;
  font: inherit;
  font-size: var(--font-size-body);
  color: var(--color-text-heading);
  text-align: left;
  cursor: pointer;
}
.workflow-flow-item:hover {
  background: var(--color-bg-subtle);
}
.workflow-flow-item.is-active {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}
.workflow-flow-item.has-issue {
  border-color: var(--color-danger);
}
.workflow-flow-item-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
}
.workflow-flow-item small {
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.workflow-flow-item small.workflow-flow-item-issue {
  color: var(--color-danger);
}
.workflow-flow-empty {
  margin: 4px 0 0;
  font-size: var(--font-size-caption);
  color: var(--color-text-muted);
}
.workflow-editor-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.workflow-editor-title {
  margin: 0;
  font-size: var(--font-size-title);
  font-weight: 600;
  color: var(--color-text-heading);
}
.workflow-readonly-alert {
  margin-bottom: var(--spacing-section);
}
.workflow-flow-node:disabled {
  cursor: default;
}
.workflow-flow-node:disabled:hover {
  border-color: var(--color-border);
}
.workflow-invalid-users {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}
.cell-sub.is-danger {
  color: var(--color-danger);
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
