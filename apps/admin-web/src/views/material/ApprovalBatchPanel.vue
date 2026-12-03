<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { getErrorMessage } from "../../api/client";
import type { ApprovalBatchItem, ProductItem } from "../../api/material";
import {
  formatDateTime,
  SOURCE_KIND_LABELS,
  withdrawWorkflowInstance,
  type WorkflowSourceKind,
} from "../../api/workflow";
import { materialRepository } from "../../material/materialRepository";
import { useMaterialStore } from "../../stores/material";
import { describeSubmitError } from "./approvalErrors";
import BatchDetailDrawer from "./BatchDetailDrawer.vue";

const props = defineProps<{ status: "pending" | "rejected"; canWrite: boolean }>();
const emit = defineEmits<{
  (e: "changed"): void;
  (e: "edit-product", product: ProductItem): void;
  (e: "error", message: string): void;
}>();

const store = useMaterialStore();
const rows = ref<ApprovalBatchItem[]>([]);
const total = ref(0);
const loading = ref(false);
const keyword = ref("");
const sourceKind = ref<WorkflowSourceKind | "">("");
const page = ref(1);
const pageSize = ref(20);
const drawerBatch = ref<ApprovalBatchItem | null>(null);
const busyId = ref("");
const sourceKindOptions = Object.entries(SOURCE_KIND_LABELS) as [WorkflowSourceKind, string][];

let requestSeq = 0;
async function load() {
  const seq = ++requestSeq;
  loading.value = true;
  try {
    const response = await materialRepository.listApprovalBatches({
      status: props.status,
      keyword: keyword.value.trim(),
      source_kind: sourceKind.value,
      page: page.value,
      page_size: pageSize.value,
    });
    if (seq !== requestSeq) return;
    rows.value = response.items;
    total.value = response.total;
  } catch (error) {
    if (seq !== requestSeq) return;
    rows.value = [];
    total.value = 0;
    emit("error", getErrorMessage(error, "提审批次加载失败"));
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

function search() {
  if (page.value !== 1) page.value = 1;
  else void load();
}

watch([page, pageSize], () => {
  void load();
});

watch(() => props.status, () => {
  drawerBatch.value = null;
  search();
});

async function afterChange() {
  emit("changed");
  await load();
}

function openDetail(row: ApprovalBatchItem) {
  drawerBatch.value = row;
}

async function withdraw(row: ApprovalBatchItem) {
  if (!row.workflow_instance_id) return;
  try {
    await ElMessageBox.confirm(
      `撤回批次「${row.title}」后，批次内产品全部退回草稿，可修改后重新提交。确认撤回？`,
      "撤回整批",
      { type: "warning", confirmButtonText: "撤回", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  busyId.value = row.id;
  try {
    await withdrawWorkflowInstance(row.workflow_instance_id);
    ElMessage.success("已撤回，产品已退回草稿");
    await afterChange();
  } catch (error) {
    emit("error", getErrorMessage(error, "撤回失败"));
  } finally {
    busyId.value = "";
  }
}

function openRejectedProductIds(row: ApprovalBatchItem) {
  return store.products
    .filter((product) => product.approval_status === "rejected" && product.latest_approval_batch_id === row.id)
    .map((product) => product.id);
}

async function resubmitAll(row: ApprovalBatchItem) {
  const ids = openRejectedProductIds(row);
  if (ids.length === 0) {
    emit("error", "该批次没有可重新提交的驳回产品");
    return;
  }
  try {
    await ElMessageBox.confirm(
      `将批次「${row.title}」中 ${ids.length} 款被驳回产品重新提交审核，请确认已按驳回原因修改。`,
      "重新提交",
      { type: "warning", confirmButtonText: "重新提交", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  busyId.value = row.id;
  try {
    const created = await store.submitApprovalBatch({ product_ids: ids });
    ElMessage.success(`已重新提交，新批次 ${created.batch_no}`);
    await afterChange();
  } catch (error) {
    emit("error", describeSubmitError(error, new Map(store.products.map((product) => [product.id, product]))));
  } finally {
    busyId.value = "";
  }
}

defineExpose({ reload: load });

onMounted(() => {
  void load();
});
</script>

<template>
  <section class="content-panel approval-batch-panel" :data-view="`batches-${status}`">
    <div class="batch-toolbar">
      <el-input
        v-model="keyword"
        clearable
        placeholder="搜索批次号 / 批次名称"
        style="width: 240px"
        @keyup.enter="search"
        @clear="search"
      />
      <el-select v-model="sourceKind" clearable placeholder="全部批次来源" style="width: 160px" @change="search">
        <el-option v-for="[value, label] in sourceKindOptions" :key="value" :label="label" :value="value" />
      </el-select>
      <el-button type="primary" @click="search">查询</el-button>
    </div>
    <el-table
      :data="rows"
      v-loading="loading"
      class="data-table"
      :empty-text="status === 'pending' ? '暂无审核中的批次' : '暂无待整改的驳回批次'"
      row-key="id"
      style="width: 100%"
    >
      <el-table-column label="批次号" width="210">
        <template #default="{ row }"><span class="code-text">{{ row.batch_no }}</span></template>
      </el-table-column>
      <el-table-column label="批次名称与来源" min-width="240">
        <template #default="{ row }">
          <div class="cell-main">{{ row.title }}</div>
          <div class="cell-sub">
            {{ SOURCE_KIND_LABELS[row.source_kind as WorkflowSourceKind] }}
            <template v-if="row.import_batch_no"> · {{ row.import_batch_no }}</template>
            · {{ row.source_party_name || "运营方自建" }}
          </div>
        </template>
      </el-table-column>
      <el-table-column label="产品数量" width="130">
        <template #default="{ row }">
          <template v-if="status === 'rejected'">
            <div><strong>{{ row.open_rejected_count }}</strong> 款待整改</div>
            <div class="cell-sub">批次共 {{ row.counts?.total ?? 0 }} 款</div>
          </template>
          <template v-else>
            <div><strong>{{ row.counts?.total ?? 0 }}</strong> 款</div>
            <div v-if="(row.counts?.rejected ?? 0) > 0" class="cell-sub">已驳回 {{ row.counts?.rejected }} 款</div>
          </template>
        </template>
      </el-table-column>
      <el-table-column :label="status === 'pending' ? '节点进度' : '驳回摘要'" min-width="220">
        <template #default="{ row }">
          <template v-if="status === 'pending'">
            <span class="status-tag processing">审核中</span>
            <div class="cell-sub">节点 {{ row.current_step_order }}/{{ row.total_steps }}：{{ row.current_node_name || "-" }}</div>
          </template>
          <template v-else>
            <span class="status-tag failed">已驳回 {{ row.open_rejected_count }} 款</span>
            <div v-if="row.latest_reject_reason" class="cell-sub reject-text">{{ row.latest_reject_reason }}</div>
          </template>
        </template>
      </el-table-column>
      <el-table-column :label="status === 'pending' ? '提交时间' : '完成时间'" width="150">
        <template #default="{ row }">
          {{ formatDateTime(status === 'pending' ? row.submitted_at : row.completed_at || row.submitted_at) }}
        </template>
      </el-table-column>
      <el-table-column label="操作" width="170" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" data-action="batch-detail" @click="openDetail(row)">详情</el-button>
          <el-button
            v-if="status === 'pending' && row.can_withdraw"
            link
            type="danger"
            size="small"
            :loading="busyId === row.id"
            data-action="withdraw-batch"
            @click="withdraw(row)"
          >
            撤回整批
          </el-button>
          <el-button
            v-if="status === 'rejected' && canWrite"
            link
            type="primary"
            size="small"
            :loading="busyId === row.id"
            data-action="resubmit-batch"
            @click="resubmitAll(row)"
          >
            重新提交
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <div v-if="total > 0" class="list-pagination">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :page-sizes="[10, 20, 50, 100]"
        :total="total"
        background
        layout="total, sizes, prev, pager, next"
        size="small"
      />
    </div>

    <BatchDetailDrawer
      :batch="drawerBatch"
      :can-write="canWrite"
      @close="drawerBatch = null"
      @changed="afterChange"
      @edit-product="(product: ProductItem) => emit('edit-product', product)"
    />
  </section>
</template>

<style scoped>
.batch-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.cell-main {
  color: var(--color-text-heading);
}
.cell-sub {
  margin-top: 2px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
.reject-text {
  color: var(--color-danger);
}
.list-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--spacing-section);
}
</style>
