<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { Picture } from "@element-plus/icons-vue";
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
  type WorkflowItemStatus,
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
const itemStatusFilter = ref<"" | WorkflowItemStatus>("");
const page = ref(1);
const pageSize = ref(20);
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
  const status = itemStatusFilter.value;
  const items = detail.value?.items ?? [];
  return items.filter((item) => {
    if (status && item.item_status !== status) return false;
    if (!keyword) return true;
    const snap = readItemSnapshot(item.snapshot);
    return [snap.name, snap.model, snap.code].some((value) => value?.toLocaleLowerCase().includes(keyword));
  });
});

const pagedItems = computed(() => {
  const start = (page.value - 1) * pageSize.value;
  return filteredItems.value.slice(start, start + pageSize.value);
});

watch([itemKeyword, itemStatusFilter, pageSize], () => {
  page.value = 1;
});

watch(
  () => filteredItems.value.length,
  (total) => {
    const maxPage = Math.max(1, Math.ceil(total / pageSize.value));
    if (page.value > maxPage) page.value = maxPage;
  },
);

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
  itemStatusFilter.value = "";
  page.value = 1;
  reasonTouched.value = false;
  detail.value = null;
  if (id) void load(id);
}, { immediate: true });

function todayIsoDate() {
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function isExpired(validUntil: string | null) {
  return Boolean(validUntil && validUntil < todayIsoDate());
}

function flagLabel(value: boolean | null) {
  if (value === null) return "未设置";
  return value ? "是" : "否";
}

function isMarked(item?: WorkflowItem) {
  if (!item?.target_id) return false;
  return Object.prototype.hasOwnProperty.call(markedRejects.value, item.target_id);
}

function rowClassName({ row }: { row: WorkflowItem }) {
  return isMarked(row) ? "is-marked-row" : "";
}

function setDecision(item: WorkflowItem, decision: "approve" | "reject") {
  if (!item?.target_id) return;
  const next = { ...markedRejects.value };
  if (decision === "reject") next[item.target_id] = next[item.target_id] ?? "";
  else delete next[item.target_id];
  markedRejects.value = next;
}

function approveAll() {
  markedRejects.value = {};
}

function snapshotOf(item?: WorkflowItem) {
  return readItemSnapshot(item?.snapshot);
}

function statusMetaOf(item?: WorkflowItem) {
  return ITEM_STATUS_META[item?.item_status ?? "pending"] ?? ITEM_STATUS_META.pending;
}

function priceText(item?: WorkflowItem) {
  const snap = snapshotOf(item);
  if (!snap.price) return "—";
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
    size="min(1280px, 92vw)"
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
            · 共 {{ detail.items.length }} 款 · 提交于 {{ formatDateTime(detail.submitted_at) }} · 流程 v{{ detail.definition_version }}
          </span>
        </div>

        <WorkflowProgress :detail="detail">
          <div class="items-block">
            <div class="drawer-toolbar">
              <div class="batch-toolbar">
                <el-input
                  v-model="itemKeyword"
                  clearable
                  placeholder="搜索产品名称 / 编号 / 型号"
                  style="width: 240px"
                />
                <el-select v-model="itemStatusFilter" clearable placeholder="审核状态" style="width: 130px">
                  <el-option label="待审" value="pending" />
                  <el-option label="已通过" value="approved" />
                  <el-option label="已驳回" value="rejected" />
                  <el-option label="已撤回" value="withdrawn" />
                </el-select>
              </div>
              <div v-if="reviewable" class="drawer-toolbar-actions">
                <div class="decision-summary" data-field="decision-summary">
                  <strong class="text-success">通过 {{ approveCount }} 款</strong>
                  <span>/</span>
                  <strong class="text-danger">驳回 {{ rejectCount }} 款</strong>
                  <el-button v-if="rejectCount > 0" size="small" data-action="approve-all" @click="approveAll">
                    全部设为通过
                  </el-button>
                </div>
              </div>
            </div>

            <el-table
              :data="pagedItems"
              class="data-table batch-product-table"
              empty-text="没有匹配的产品"
              row-key="id"
              :row-class-name="rowClassName"
              style="width: 100%"
            >
              <el-table-column label="产品编号" width="160" show-overflow-tooltip>
                <template #default="{ row }">
                  <span class="code-text">{{ snapshotOf(row).code || "—" }}</span>
                </template>
              </el-table-column>
              <el-table-column label="图片" width="84" align="center">
                <template #default="{ row }">
                  <el-image
                    v-if="snapshotOf(row).image_url"
                    class="inline-thumb is-previewable"
                    :src="snapshotOf(row).image_url!"
                    :alt="snapshotOf(row).name"
                    :preview-src-list="[snapshotOf(row).image_url!]"
                    preview-teleported
                    fit="contain"
                  >
                    <template #error>
                      <div class="inline-thumb-placeholder"><el-icon><Picture /></el-icon></div>
                    </template>
                  </el-image>
                  <div v-else class="inline-thumb">
                    <div class="inline-thumb-placeholder"><el-icon><Picture /></el-icon></div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="产品名称" min-width="180">
                <template #default="{ row }">{{ snapshotOf(row).name }}</template>
              </el-table-column>
              <el-table-column label="型号" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ snapshotOf(row).model || "-" }}</template>
              </el-table-column>
              <el-table-column label="规格" min-width="140" show-overflow-tooltip>
                <template #default="{ row }">{{ snapshotOf(row).specs || "-" }}</template>
              </el-table-column>
              <el-table-column label="类目" min-width="140" show-overflow-tooltip>
                <template #default="{ row }">{{ snapshotOf(row).category_name || "未设置" }}</template>
              </el-table-column>
              <el-table-column label="品牌" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ snapshotOf(row).brand_name || "未设置品牌" }}</template>
              </el-table-column>
              <el-table-column label="价格（元）" width="120">
                <template #default="{ row }">{{ priceText(row) }}</template>
              </el-table-column>
              <el-table-column label="有效期" width="120">
                <template #default="{ row }">
                  <span :class="{ 'expired-text': isExpired(snapshotOf(row).valid_until) }">
                    {{ snapshotOf(row).valid_until || "长期有效" }}
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="交付标准" width="88">
                <template #default="{ row }">{{ flagLabel(snapshotOf(row).is_delivery_standard) }}</template>
              </el-table-column>
              <el-table-column label="集采" width="88">
                <template #default="{ row }">{{ flagLabel(snapshotOf(row).is_centralized) }}</template>
              </el-table-column>
              <el-table-column label="备注" min-width="140" show-overflow-tooltip>
                <template #default="{ row }">{{ snapshotOf(row).remark || "—" }}</template>
              </el-table-column>
              <el-table-column
                :label="reviewable ? '审核结论' : '审核状态'"
                :width="reviewable ? 240 : 180"
                fixed="right"
              >
                <template #default="{ row }">
                  <div class="review-decision-cell" data-field="review-item">
                    <template v-if="reviewable && row.item_status === 'pending'">
                      <el-radio-group
                        :model-value="isMarked(row) ? 'reject' : 'approve'"
                        size="small"
                        data-field="item-decision"
                        @update:model-value="(value: unknown) => setDecision(row, value === 'reject' ? 'reject' : 'approve')"
                      >
                        <el-radio-button value="approve">✓ 通过</el-radio-button>
                        <el-radio-button value="reject">✕ 驳回</el-radio-button>
                      </el-radio-group>
                      <el-input
                        v-if="isMarked(row)"
                        v-model="markedRejects[row.target_id]"
                        size="small"
                        class="item-reason"
                        :class="{ 'is-error': reasonTouched && !markedRejects[row.target_id]?.trim() }"
                        maxlength="1000"
                        placeholder="必填：填写驳回原因"
                        data-field="item-reject-reason"
                      />
                    </template>
                    <template v-else>
                      <span :class="['status-tag', statusMetaOf(row).tone]">
                        {{ statusMetaOf(row).label }}
                      </span>
                      <div v-if="row.item_status === 'rejected' && row.reject_reason" class="item-reject-text">
                        驳回原因：{{ row.reject_reason }}
                        <span v-if="row.handled_by_name" class="meta-text">
                          （{{ row.handled_by_name }} · {{ formatDateTime(row.handled_at) }}）
                        </span>
                      </div>
                    </template>
                  </div>
                </template>
              </el-table-column>
            </el-table>

            <div v-if="filteredItems.length > 0" class="list-pagination">
              <el-pagination
                v-model:current-page="page"
                v-model:page-size="pageSize"
                :page-sizes="[10, 20, 50, 100]"
                :total="filteredItems.length"
                background
                layout="total, sizes, prev, pager, next"
                size="small"
              />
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
  gap: 12px;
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
.items-block {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.drawer-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.batch-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.drawer-toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.decision-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.text-success {
  color: var(--color-success);
}
.text-danger {
  color: var(--color-danger);
}
.batch-product-table :deep(.el-table__cell) {
  padding: 10px 8px;
  vertical-align: middle;
}
.batch-product-table :deep(.el-table__cell .cell) {
  padding: 0 6px;
}
.batch-product-table :deep(.is-marked-row td) {
  background: var(--color-bg-subtle);
}
.inline-thumb {
  width: 40px;
  height: 40px;
  display: block;
  margin: 0 auto;
  border-radius: var(--radius-tag);
  background: var(--color-bg-subtle);
}
.inline-thumb.is-previewable {
  cursor: pointer;
}
.inline-thumb-placeholder {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: var(--color-text-muted);
}
.expired-text {
  color: var(--color-danger);
}
.review-decision-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}
.item-reason {
  width: 100%;
}
.item-reason.is-error :deep(.el-input__wrapper) {
  box-shadow: 0 0 0 1px var(--color-danger) inset;
}
.item-reject-text {
  font-size: var(--font-size-caption);
  color: var(--color-danger);
  line-height: 1.4;
  white-space: normal;
}
.list-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--spacing-section);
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
