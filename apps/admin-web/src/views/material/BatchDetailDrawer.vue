<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { Picture } from "@element-plus/icons-vue";
import { getErrorMessage } from "../../api/client";
import type { ApprovalBatchItem, ProductItem } from "../../api/material";
import {
  formatDateTime,
  getWorkflowInstance,
  INSTANCE_STATUS_META,
  ITEM_STATUS_META,
  readItemSnapshot,
  SOURCE_KIND_LABELS,
  unitLabel,
  withdrawWorkflowInstance,
  type WorkflowInstanceDetail,
  type WorkflowItem,
  type WorkflowItemStatus,
} from "../../api/workflow";
import { useMaterialStore } from "../../stores/material";
import { describeSubmitError } from "./approvalErrors";
import WorkflowProgress from "./WorkflowProgress.vue";

const props = defineProps<{ batch: ApprovalBatchItem | null; canWrite: boolean }>();
const emit = defineEmits<{
  (e: "close"): void;
  (e: "changed"): void;
  (e: "edit-product", product: ProductItem): void;
}>();

const store = useMaterialStore();
const visible = computed({
  get: () => props.batch !== null,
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
const selectedIds = ref<string[]>([]);
const submitting = ref<"" | "withdraw" | "resubmit">("");

const productById = computed(() => new Map(store.products.map((product) => [product.id, product])));

/** 仍停留在本批次驳回态、可整改重提的产品 */
function rectifiable(item?: WorkflowItem): ProductItem | null {
  if (!props.batch || !item?.target_id || item.item_status !== "rejected") return null;
  const product = productById.value.get(item.target_id);
  if (!product) return null;
  return product.approval_status === "rejected" && product.latest_approval_batch_id === props.batch.id
    ? product
    : null;
}

const rectifiableIds = computed(() => (detail.value?.items ?? [])
  .filter((item) => rectifiable(item) !== null)
  .map((item) => item.target_id));

const allRectifiableSelected = computed(
  () => rectifiableIds.value.length > 0 && rectifiableIds.value.every((id) => selectedIds.value.includes(id)),
);
const someRectifiableSelected = computed(
  () => !allRectifiableSelected.value && rectifiableIds.value.some((id) => selectedIds.value.includes(id)),
);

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

async function load() {
  const instanceId = props.batch?.workflow_instance_id;
  if (!instanceId) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    detail.value = await getWorkflowInstance(instanceId);
  } catch (error) {
    detail.value = null;
    errorMsg.value = getErrorMessage(error, "批次详情加载失败");
  } finally {
    loading.value = false;
  }
}

watch(() => props.batch?.id, (id) => {
  detail.value = null;
  selectedIds.value = [];
  itemKeyword.value = "";
  itemStatusFilter.value = "";
  page.value = 1;
  errorMsg.value = "";
  if (id) void load();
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

function toggleItem(targetId: string, checked: boolean) {
  selectedIds.value = checked
    ? [...new Set([...selectedIds.value, targetId])]
    : selectedIds.value.filter((id) => id !== targetId);
}

function toggleAllRectifiable(checked: boolean) {
  selectedIds.value = checked ? [...rectifiableIds.value] : [];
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

async function withdraw() {
  const instanceId = props.batch?.workflow_instance_id;
  if (!instanceId) return;
  try {
    await ElMessageBox.confirm("撤回后批次内产品全部退回草稿，可修改后重新提交。确认撤回整批？", "撤回整批", {
      type: "warning",
      confirmButtonText: "撤回",
      cancelButtonText: "取消",
    });
  } catch {
    return;
  }
  submitting.value = "withdraw";
  errorMsg.value = "";
  try {
    detail.value = await withdrawWorkflowInstance(instanceId);
    ElMessage.success("已撤回，产品已退回草稿");
    emit("changed");
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "撤回失败");
  } finally {
    submitting.value = "";
  }
}

async function resubmit() {
  const ids = selectedIds.value.filter((id) => rectifiableIds.value.includes(id));
  if (ids.length === 0) return;
  submitting.value = "resubmit";
  errorMsg.value = "";
  try {
    const created = await store.submitApprovalBatch({ product_ids: ids });
    ElMessage.success(`已重新提交 ${ids.length} 款产品，新批次 ${created.batch_no}`);
    selectedIds.value = [];
    emit("changed");
    await load();
  } catch (error) {
    errorMsg.value = describeSubmitError(error, productById.value);
  } finally {
    submitting.value = "";
  }
}

function editProduct(item: WorkflowItem) {
  const product = rectifiable(item);
  if (product) emit("edit-product", product);
}
</script>

<template>
  <el-drawer
    v-model="visible"
    size="min(1280px, 92vw)"
    class="batch-detail-drawer"
    :title="batch ? `批次详情 · ${batch.title}` : '批次详情'"
    destroy-on-close
  >
    <div v-loading="loading" class="drawer-body">
      <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />
      <template v-if="batch">
        <div class="drawer-meta">
          <span class="code-text">{{ batch.batch_no }}</span>
          <span class="status-tag closed">{{ SOURCE_KIND_LABELS[batch.source_kind] }}</span>
          <span :class="['status-tag', INSTANCE_STATUS_META[detail?.status ?? batch.status].tone]" data-field="batch-status">
            {{ INSTANCE_STATUS_META[detail?.status ?? batch.status].label }}
          </span>
          <span class="meta-text">
            <template v-if="batch.import_batch_no">导入批次 {{ batch.import_batch_no }} · </template>
            {{ batch.source_party_name || "运营方自建" }} · 发起人 {{ batch.applicant_name || "-" }}
            <template v-if="detail"> · 共 {{ detail.items.length }} 款</template>
            · 提交于 {{ formatDateTime(batch.submitted_at) }}
          </span>
        </div>

        <WorkflowProgress v-if="detail" :detail="detail">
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
            </div>

            <el-table
              :data="pagedItems"
              class="data-table batch-product-table"
              empty-text="暂无批次产品"
              row-key="id"
              style="width: 100%"
            >
              <el-table-column v-if="canWrite && rectifiableIds.length > 0" width="44" align="center">
                <template #header>
                  <el-checkbox
                    :model-value="allRectifiableSelected"
                    :indeterminate="someRectifiableSelected"
                    aria-label="全选可重提产品"
                    @update:model-value="(checked: unknown) => toggleAllRectifiable(Boolean(checked))"
                  />
                </template>
                <template #default="{ row }">
                  <el-checkbox
                    v-if="rectifiable(row)"
                    :model-value="selectedIds.includes(row.target_id)"
                    :aria-label="`选择${snapshotOf(row).name}`"
                    data-field="batch-item-checkbox"
                    @update:model-value="(checked: unknown) => toggleItem(row.target_id, Boolean(checked))"
                  />
                </template>
              </el-table-column>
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
              <el-table-column label="审核状态" width="180" fixed="right">
                <template #default="{ row }">
                  <div class="status-cell" data-field="batch-item">
                    <span :class="['status-tag', statusMetaOf(row).tone]">
                      {{ statusMetaOf(row).label }}
                    </span>
                    <div v-if="row.item_status === 'rejected' && row.reject_reason" class="item-reject-text">
                      驳回原因：{{ row.reject_reason }}
                    </div>
                  </div>
                </template>
              </el-table-column>
              <el-table-column v-if="canWrite && rectifiableIds.length > 0" label="操作" width="76" fixed="right">
                <template #default="{ row }">
                  <div class="inline-row-actions">
                    <el-button
                      v-if="rectifiable(row)"
                      link
                      type="primary"
                      size="small"
                      data-action="edit-rejected"
                      @click="editProduct(row)"
                    >
                      修改
                    </el-button>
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
        </WorkflowProgress>
      </template>
    </div>
    <template #footer>
      <div class="drawer-footer">
        <el-button @click="visible = false">关闭</el-button>
        <el-button
          v-if="detail?.can_withdraw && detail.status === 'pending'"
          type="danger"
          plain
          :loading="submitting === 'withdraw'"
          data-action="withdraw-batch"
          @click="withdraw"
        >
          撤回整批
        </el-button>
        <el-button
          v-if="canWrite && rectifiableIds.length > 0"
          type="primary"
          :disabled="selectedIds.length === 0"
          :loading="submitting === 'resubmit'"
          data-action="resubmit-selected"
          @click="resubmit"
        >
          重新提交选中（{{ selectedIds.length }}）
        </el-button>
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
.batch-product-table :deep(.el-table__cell) {
  padding: 10px 8px;
  vertical-align: middle;
}
.batch-product-table :deep(.el-table__cell .cell) {
  padding: 0 6px;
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
.status-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}
.inline-row-actions {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  white-space: nowrap;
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
  justify-content: flex-end;
  gap: 8px;
}
</style>
