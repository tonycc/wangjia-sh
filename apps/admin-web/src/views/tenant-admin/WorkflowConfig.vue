<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { ArrowLeft, ArrowRight, Delete, Plus } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import {
  createWorkflowDefinition,
  designatedText,
  deleteWorkflowDefinition,
  formatDateTime,
  getWorkflowDefinition,
  listWorkflowDefinitions,
  listWorkflowScopeOptions,
  PRODUCT_LISTING_BIZ_TYPE,
  updateWorkflowDefinition,
  type WorkflowDefinition,
  type WorkflowRoleOption,
} from "../../api/workflow";

// 单条审批流程配置：definitionId 为空时是新建供应商流程的草稿（来自 query 的 scope_id / copy）
const props = defineProps<{ definitionId: string }>();
const route = useRoute();
const router = useRouter();
const LIST_PATH = "/supply/settings/workflows";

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

const definition = ref<WorkflowDefinition | null>(null);
const enabled = ref(true);
const nodes = ref<EditableNode[]>([]);
let nodeKeySeed = 0;
// 流程图中当前选中的节点（按 key 追踪，移动后仍选中同一节点）
const selectedKey = ref<number | null>(null);
const selectedIndex = computed(() => nodes.value.findIndex((node) => node.key === selectedKey.value));
const selectedNode = computed(() => (selectedIndex.value >= 0 ? nodes.value[selectedIndex.value] : null));

const isDraft = computed(() => definition.value?.id === DRAFT_ID);
// 默认流程的启用状态即免审总开关
const masterEnabled = computed(() => definition.value?.master_enabled ?? true);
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

async function loadDefinition() {
  loading.value = true;
  errorMsg.value = "";
  try {
    if (props.definitionId) {
      applyDefinition(await getWorkflowDefinition(props.definitionId), false);
    } else {
      await loadDraft();
    }
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流程加载失败");
  } finally {
    loading.value = false;
  }
}

// 新建供应商流程草稿：以默认流程的最新版本为底稿，可选复制节点（只保留仍有效的指定人员）
async function loadDraft() {
  const scopeId = typeof route.query.scope_id === "string" ? route.query.scope_id : "";
  const copy = route.query.copy !== "0";
  const [list, options] = await Promise.all([listWorkflowDefinitions(), listWorkflowScopeOptions()]);
  const option = options.items.find((item) => item.id === scopeId);
  if (!option) {
    errorMsg.value = "供应商不存在或不可选，请返回列表重新选择";
    return;
  }
  if (option.has_definition) {
    errorMsg.value = `「${option.name}」已有独立流程，请返回列表直接配置`;
    return;
  }
  const defaultItem = list.items.find((item) => !item.scope);
  if (!defaultItem) return;
  const base = await getWorkflowDefinition(defaultItem.id);
  const draft: WorkflowDefinition = {
    ...base,
    id: DRAFT_ID,
    version: 0,
    enabled: true,
    scope: { type: "brand_party", id: option.id, name: option.name, status: option.status },
    nodes: copy ? base.nodes : [],
    in_flight_count: 0,
    updated_at: null,
  };
  definition.value = draft;
  enabled.value = true;
  rememberUserNames(base);
  nodes.value = toEditableNodes(draft.nodes, false);
  selectedKey.value = nodes.value[0]?.key ?? null;
}

// 离开页面（含返回列表）时若有未保存修改需确认
let skipLeaveGuard = false;
onBeforeRouteLeave(async () => {
  if (skipLeaveGuard || !dirty.value) return true;
  try {
    await ElMessageBox.confirm("当前流程有未保存的修改，离开后将丢失。确认离开？", "离开页面", {
      type: "warning",
      confirmButtonText: "放弃修改",
      cancelButtonText: "继续编辑",
    });
    return true;
  } catch {
    return false;
  }
});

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
      applyDefinition(created);
      ElMessage.success("供应商审批流已创建");
      skipLeaveGuard = true;
      await router.replace(`${LIST_PATH}/${encodeURIComponent(created.id)}`);
      skipLeaveGuard = false;
      return;
    }
    const saved = await updateWorkflowDefinition(current.id, {
      ...(isDefaultFlow.value ? { enabled: enabled.value } : {}),
      nodes: nodesPayload(),
    });
    applyDefinition(saved);
    ElMessage.success("审批流已保存");
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "审批流保存失败");
  } finally {
    saving.value = false;
  }
}

// ---------------------------------------------------------------------------
// 放弃新建与删除供应商流程
// ---------------------------------------------------------------------------
async function cancelDraft() {
  try {
    await ElMessageBox.confirm("放弃新建该供应商流程？", "放弃新建", {
      type: "warning",
      confirmButtonText: "放弃",
      cancelButtonText: "继续编辑",
    });
  } catch {
    return;
  }
  skipLeaveGuard = true;
  await router.push(LIST_PATH);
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
    await deleteWorkflowDefinition(current.id);
    ElMessage.success("供应商流程已删除");
    skipLeaveGuard = true;
    await router.push(LIST_PATH);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "删除流程失败");
  } finally {
    saving.value = false;
  }
}

watch(() => props.definitionId, (value, previous) => {
  // 新建保存后路由切到正式 ID，此时已是最新数据，无需重复加载
  if (value && value === definition.value?.id) return;
  if (value !== previous) void loadDefinition();
});

onMounted(() => {
  void loadDefinition();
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
      <template v-if="definition">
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
      </template>
    </section>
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
</style>
