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
  withdrawWorkflowInstance,
  type WorkflowInstanceDetail,
  type WorkflowItem,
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
const selectedIds = ref<string[]>([]);
const submitting = ref<"" | "withdraw" | "resubmit">("");

const productById = computed(() => new Map(store.products.map((product) => [product.id, product])));

/** 仍停留在本批次驳回态、可整改重提的产品 */
function rectifiable(item: WorkflowItem): ProductItem | null {
  if (!props.batch || item.item_status !== "rejected") return null;
  const product = productById.value.get(item.target_id);
  if (!product) return null;
  return product.approval_status === "rejected" && product.latest_approval_batch_id === props.batch.id
    ? product
    : null;
}

const rectifiableIds = computed(() => (detail.value?.items ?? [])
  .filter((item) => rectifiable(item) !== null)
  .map((item) => item.target_id));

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
  errorMsg.value = "";
  if (id) void load();
}, { immediate: true });

function toggleItem(targetId: string, checked: boolean) {
  selectedIds.value = checked
    ? [...new Set([...selectedIds.value, targetId])]
    : selectedIds.value.filter((id) => id !== targetId);
}

function snapshotOf(item: WorkflowItem) {
  return readItemSnapshot(item.snapshot);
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
    size="760px"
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
            · 提交于 {{ formatDateTime(batch.submitted_at) }}
          </span>
        </div>

        <WorkflowProgress v-if="detail" :detail="detail">
          <div class="items-block">
            <div class="items-header">
              <div class="block-title">批次内产品明细（共 {{ detail.items.length }} 款）</div>
              <span v-if="canWrite && rectifiableIds.length > 0" class="meta-text">
                {{ rectifiableIds.length }} 款被驳回产品可修改后勾选重新提交
              </span>
            </div>
            <div class="item-list">
              <div v-for="item in detail.items" :key="item.id" class="item-row" data-field="batch-item">
                <div class="item-main">
                  <el-checkbox
                    v-if="canWrite && rectifiable(item)"
                    :model-value="selectedIds.includes(item.target_id)"
                    :aria-label="`选择${snapshotOf(item).name}`"
                    @update:model-value="(checked: unknown) => toggleItem(item.target_id, Boolean(checked))"
                  />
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
                      {{ [snapshotOf(item).model, snapshotOf(item).specs, snapshotOf(item).price].filter(Boolean).join(" · ") || "-" }}
                    </div>
                  </div>
                  <span :class="['status-tag', ITEM_STATUS_META[item.item_status].tone]">
                    {{ ITEM_STATUS_META[item.item_status].label }}
                  </span>
                  <el-button
                    v-if="canWrite && rectifiable(item)"
                    link
                    type="primary"
                    size="small"
                    data-action="edit-rejected"
                    @click="editProduct(item)"
                  >
                    修改
                  </el-button>
                </div>
                <div v-if="item.item_status === 'rejected' && item.reject_reason" class="item-reject-text">
                  驳回原因：{{ item.reject_reason }}
                </div>
              </div>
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
.items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}
.block-title {
  font-size: var(--font-size-body);
  font-weight: 600;
  color: var(--color-text-heading);
}
.item-list {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}
.item-row {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--color-border);
}
.item-row:last-child {
  border-bottom: 0;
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
.item-reject-text {
  font-size: var(--font-size-caption);
  color: var(--color-danger);
}
.drawer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
