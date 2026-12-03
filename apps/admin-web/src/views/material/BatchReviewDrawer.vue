<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { Picture, Search } from "@element-plus/icons-vue";
import { getErrorCode, getErrorMessage } from "../../api/client";
import {
  approveWorkflowTask,
  formatDateTime,
  getWorkflowInstance,
  INSTANCE_STATUS_META,
  ITEM_STATUS_META,
  readBatchSummary,
  readItemSnapshot,
  rejectWorkflowTask,
  SOURCE_KIND_LABELS,
  unitLabel,
  type WorkflowInstanceDetail,
  type WorkflowItem,
} from "../../api/workflow";
import WorkflowProgress from "./WorkflowProgress.vue";

const props = defineProps<{ instanceId: string | null }>();
const emit = defineEmits<{ (e: "close"): void; (e: "updated"): void }>();

const visible = computed({
  get: () => props.instanceId !== null,
  set: (value: boolean) => {
    if (!value) emit("close");
  },
});

const detail = ref<WorkflowInstanceDetail | null>(null);
const loading = ref(false);
const errorMsg = ref("");
const itemKeyword = ref("");
const comment = ref("");
const submitting = ref<"" | "approve" | "reject">("");
/** 标记为驳回的产品：target_id → 驳回原因 */
const markedRejects = ref<Record<string, string>>({});
const reasonTouched = ref(false);

const summary = computed(() => readBatchSummary(detail.value?.summary));
const reviewable = computed(() => Boolean(
  detail.value?.can_review && detail.value.current_task_id && detail.value.status === "pending",
));
const pendingItems = computed(() => (detail.value?.items ?? []).filter((item) => item.item_status === "pending"));
const rejectCount = computed(() => Object.keys(markedRejects.value).length);
const approveCount = computed(() => pendingItems.value.length - rejectCount.value);
const approveLabel = computed(() => (rejectCount.value === 0
  ? "整批通过"
  : `确认部分通过（通过 ${approveCount.value} 款，驳回 ${rejectCount.value} 款）`));

const filteredItems = computed(() => {
  const keyword = itemKeyword.value.trim().toLocaleLowerCase();
  const items = detail.value?.items ?? [];
  if (!keyword) return items;
  return items.filter((item) => {
    const snap = readItemSnapshot(item.snapshot);
    return [snap.name, snap.model, snap.code].some((value) => value?.toLocaleLowerCase().includes(keyword));
  });
});

async function load(id: string) {
  loading.value = true;
  errorMsg.value = "";
  try {
    detail.value = await getWorkflowInstance(id);
  } catch (error) {
    detail.value = null;
    errorMsg.value = getErrorMessage(error, "批次详情加载失败");
  } finally {
    loading.value = false;
  }
}

watch(() => props.instanceId, (id) => {
  markedRejects.value = {};
  comment.value = "";
  itemKeyword.value = "";
  reasonTouched.value = false;
  detail.value = null;
  if (id) void load(id);
}, { immediate: true });

function isMarked(item: WorkflowItem) {
  return Object.prototype.hasOwnProperty.call(markedRejects.value, item.target_id);
}

function setDecision(item: WorkflowItem, decision: "approve" | "reject") {
  const next = { ...markedRejects.value };
  if (decision === "reject") next[item.target_id] = next[item.target_id] ?? "";
  else delete next[item.target_id];
  markedRejects.value = next;
}

function approveAll() {
  markedRejects.value = {};
}

function snapshotOf(item: WorkflowItem) {
  return readItemSnapshot(item.snapshot);
}

function priceText(item: WorkflowItem) {
  const snap = snapshotOf(item);
  if (!snap.price) return "暂无价格";
  return snap.unit ? `${snap.price} / ${unitLabel(snap.unit)}` : snap.price;
}

async function handleActionError(error: unknown, fallback: string) {
  if (getErrorCode(error) === "TASK_ALREADY_HANDLED") {
    ElMessage.warning("该批次已被他人处理，已刷新最新状态");
    emit("updated");
    if (props.instanceId) await load(props.instanceId);
    return;
  }
  errorMsg.value = getErrorMessage(error, fallback);
}

async function approve() {
  const taskId = detail.value?.current_task_id;
  if (!taskId || approveCount.value <= 0) return;
  reasonTouched.value = true;
  const missing = Object.entries(markedRejects.value).filter(([, reason]) => !reason.trim());
  if (missing.length > 0) {
    errorMsg.value = `还有 ${missing.length} 款驳回产品未填写驳回原因`;
    return;
  }
  submitting.value = "approve";
  errorMsg.value = "";
  try {
    detail.value = await approveWorkflowTask(taskId, {
      comment: comment.value.trim() || null,
      rejected_items: Object.entries(markedRejects.value)
        .map(([target_id, reason]) => ({ target_id, reason: reason.trim() })),
    });
    ElMessage.success(rejectCount.value > 0 ? "已部分通过" : "已整批通过");
    markedRejects.value = {};
    comment.value = "";
    emit("updated");
  } catch (error) {
    await handleActionError(error, "审核提交失败");
  } finally {
    submitting.value = "";
  }
}

async function reject() {
  const taskId = detail.value?.current_task_id;
  if (!taskId) return;
  if (!comment.value.trim()) {
    errorMsg.value = "整批驳回必须填写审批意见";
    return;
  }
  submitting.value = "reject";
  errorMsg.value = "";
  try {
    detail.value = await rejectWorkflowTask(taskId, comment.value.trim());
    ElMessage.success("已整批驳回");
    markedRejects.value = {};
    comment.value = "";
    emit("updated");
  } catch (error) {
    await handleActionError(error, "驳回失败");
  } finally {
    submitting.value = "";
  }
}
</script>

<template>
  <el-drawer
    v-model="visible"
    size="760px"
    class="batch-review-drawer"
    :title="detail ? `批次审核 · ${detail.title}` : '批次审核'"
    destroy-on-close
  >
    <div v-loading="loading" class="drawer-body">
      <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />
      <template v-if="detail">
        <div class="drawer-meta">
          <span class="code-text">{{ summary.batch_no || "-" }}</span>
          <span v-if="summary.source_kind" class="status-tag closed">{{ SOURCE_KIND_LABELS[summary.source_kind] }}</span>
          <span :class="['status-tag', INSTANCE_STATUS_META[detail.status].tone]" data-field="instance-status">
            {{ INSTANCE_STATUS_META[detail.status].label }}
          </span>
          <span class="meta-text">
            {{ summary.source_party_name || "运营方自建" }} · 发起人 {{ detail.applicant_name || "-" }}
            · 提交于 {{ formatDateTime(detail.submitted_at) }} · 流程 v{{ detail.definition_version }}
          </span>
        </div>

        <WorkflowProgress :detail="detail">
          <div class="items-block">
            <div class="items-header">
              <div class="block-title">批次内产品明细（共 {{ detail.items.length }} 款）</div>
              <div v-if="reviewable" class="decision-summary" data-field="decision-summary">
                当前结论：<strong class="text-success">通过 {{ approveCount }} 款</strong>
                / <strong class="text-danger">驳回 {{ rejectCount }} 款</strong>
                <el-button v-if="rejectCount > 0" size="small" data-action="approve-all" @click="approveAll">全部设为通过</el-button>
              </div>
            </div>
            <div class="items-toolbar">
              <el-input
                v-model="itemKeyword"
                class="item-search"
                clearable
                :prefix-icon="Search"
                placeholder="筛选批次内产品名称 / 型号 / 编号"
              />
              <span class="meta-text">显示 {{ filteredItems.length }} / {{ detail.items.length }} 款</span>
            </div>
            <div class="item-list">
              <div
                v-for="item in filteredItems"
                :key="item.id"
                class="item-row"
                :class="{ 'is-marked': isMarked(item) }"
                data-field="review-item"
              >
                <div class="item-main">
                  <el-image v-if="snapshotOf(item).image_url" class="item-thumb" :src="snapshotOf(item).image_url!" fit="contain">
                    <template #error>
                      <div class="item-thumb-placeholder"><el-icon><Picture /></el-icon></div>
                    </template>
                  </el-image>
                  <div v-else class="item-thumb"><div class="item-thumb-placeholder"><el-icon><Picture /></el-icon></div></div>
                  <div class="item-info">
                    <div class="item-name">
                      {{ snapshotOf(item).name }}
                      <span v-if="snapshotOf(item).code" class="code-text">{{ snapshotOf(item).code }}</span>
                    </div>
                    <div class="meta-text">
                      {{ [snapshotOf(item).brand_name, snapshotOf(item).model, snapshotOf(item).specs, snapshotOf(item).category_name].filter(Boolean).join(" · ") || "-" }}
                    </div>
                    <div class="meta-text">
                      <strong>{{ priceText(item) }}</strong> · 有效期至 {{ snapshotOf(item).valid_until || "长期有效" }}
                    </div>
                  </div>
                  <div class="item-decision">
                    <el-radio-group
                      v-if="reviewable && item.item_status === 'pending'"
                      :model-value="isMarked(item) ? 'reject' : 'approve'"
                      size="small"
                      data-field="item-decision"
                      @update:model-value="(value: unknown) => setDecision(item, value === 'reject' ? 'reject' : 'approve')"
                    >
                      <el-radio-button value="approve">✓ 通过</el-radio-button>
                      <el-radio-button value="reject">✕ 驳回</el-radio-button>
                    </el-radio-group>
                    <span v-else :class="['status-tag', ITEM_STATUS_META[item.item_status].tone]">
                      {{ ITEM_STATUS_META[item.item_status].label }}
                    </span>
                  </div>
                </div>
                <el-input
                  v-if="isMarked(item)"
                  v-model="markedRejects[item.target_id]"
                  class="item-reason"
                  :class="{ 'is-error': reasonTouched && !markedRejects[item.target_id]?.trim() }"
                  maxlength="1000"
                  placeholder="必填：填写该产品的驳回原因（如：报价超标 / 规格不符）"
                  data-field="item-reject-reason"
                />
                <div v-else-if="item.item_status === 'rejected' && item.reject_reason" class="item-reject-text">
                  驳回原因：{{ item.reject_reason }}
                  <span v-if="item.handled_by_name" class="meta-text">（{{ item.handled_by_name }} · {{ formatDateTime(item.handled_at) }}）</span>
                </div>
              </div>
              <el-empty v-if="filteredItems.length === 0" description="没有匹配的产品" :image-size="60" />
            </div>
          </div>
          <el-form v-if="reviewable" label-position="top" @submit.prevent>
            <el-form-item label="批次审批意见（通过选填；整批驳回必填）">
              <el-input
                v-model="comment"
                type="textarea"
                :rows="2"
                maxlength="1000"
                placeholder="请输入本批次审核意见或整批驳回原因"
                data-field="review-comment"
              />
            </el-form-item>
          </el-form>
        </WorkflowProgress>
      </template>
    </div>
    <template #footer>
      <div class="drawer-footer">
        <span class="meta-text">
          <template v-if="reviewable">待审 {{ pendingItems.length }} 款：将通过 {{ approveCount }} 款、驳回 {{ rejectCount }} 款</template>
        </span>
        <div class="drawer-footer-actions">
          <el-button @click="visible = false">关闭</el-button>
          <template v-if="reviewable">
            <el-button
              type="danger"
              :loading="submitting === 'reject'"
              :disabled="submitting === 'approve'"
              data-action="reject-batch"
              @click="reject"
            >
              整批驳回
            </el-button>
            <el-button
              type="success"
              :loading="submitting === 'approve'"
              :disabled="approveCount <= 0 || submitting === 'reject'"
              data-action="approve-batch"
              @click="approve"
            >
              {{ approveLabel }}
            </el-button>
          </template>
        </div>
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-section);
  min-height: 200px;
}
.drawer-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.meta-text {
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.block-title {
  font-size: var(--font-size-body);
  font-weight: 600;
  color: var(--color-text-heading);
}
.items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.decision-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--font-size-caption);
}
.text-success {
  color: var(--color-success);
}
.text-danger {
  color: var(--color-danger);
}
.items-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  border: 1px solid var(--color-border);
  border-bottom: 0;
  border-radius: var(--radius-card) var(--radius-card) 0 0;
  background: var(--color-bg-subtle);
}
.item-search {
  width: 280px;
}
.item-list {
  border: 1px solid var(--color-border);
  border-radius: 0 0 var(--radius-card) var(--radius-card);
}
.item-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--color-border);
}
.item-row:last-child {
  border-bottom: 0;
}
.item-row.is-marked {
  background: var(--color-bg-subtle);
}
.item-main {
  display: flex;
  align-items: center;
  gap: 12px;
}
.item-thumb {
  flex-shrink: 0;
  width: 44px;
  height: 44px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
}
.item-thumb-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  color: var(--color-text-muted);
}
.item-info {
  flex: 1;
  min-width: 0;
}
.item-name {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--font-size-body);
  color: var(--color-text-heading);
}
.item-decision {
  flex-shrink: 0;
}
.item-reason.is-error :deep(.el-input__wrapper) {
  box-shadow: 0 0 0 1px var(--color-danger) inset;
}
.item-reject-text {
  font-size: var(--font-size-caption);
  color: var(--color-danger);
}
.drawer-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.drawer-footer-actions {
  display: flex;
  gap: 8px;
}
</style>
