<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { getErrorMessage } from "../../api/client";
import {
  assigneeCaption,
  batchWorkflowTaskAction,
  formatDateTime,
  INSTANCE_STATUS_META,
  listWorkflowTasks,
  readBatchSummary,
  SOURCE_KIND_LABELS,
  type BatchTaskActionResponse,
  type WorkflowInstanceSummary,
  type WorkflowSourceKind,
  type WorkflowTaskTab,
} from "../../api/workflow";
import { useWorkflowStore } from "../../stores/workflow";
import BatchReviewDrawer from "./BatchReviewDrawer.vue";

const workflow = useWorkflowStore();

const statusTabs: { key: WorkflowTaskTab; label: string }[] = [
  { key: "pending", label: "待我审核" },
  { key: "handled", label: "我已审核" },
  { key: "all", label: "全部批次" },
];

const tab = ref<WorkflowTaskTab>("pending");
const keyword = ref("");
const sourceKind = ref<WorkflowSourceKind | "">("");
const page = ref(1);
const pageSize = ref(20);
const rows = ref<WorkflowInstanceSummary[]>([]);
const total = ref(0);
const tabCounts = ref<Record<WorkflowTaskTab, number>>({ pending: 0, handled: 0, all: 0 });
const loading = ref(false);
const errorMsg = ref("");
const selection = ref<WorkflowInstanceSummary[]>([]);
const batchSubmitting = ref(false);
const batchFailures = ref<{ title: string; message: string }[]>([]);
const drawerInstanceId = ref<string | null>(null);

const sourceKindOptions = Object.entries(SOURCE_KIND_LABELS) as [WorkflowSourceKind, string][];

let requestSeq = 0;
async function load() {
  const seq = ++requestSeq;
  loading.value = true;
  errorMsg.value = "";
  try {
    const response = await listWorkflowTasks({
      tab: tab.value,
      keyword: keyword.value.trim(),
      source_kind: sourceKind.value,
      page: page.value,
      page_size: pageSize.value,
    });
    if (seq !== requestSeq) return;
    rows.value = response.items;
    total.value = response.total;
    tabCounts.value = { ...response.tab_counts };
    if (!keyword.value.trim() && !sourceKind.value) workflow.setPendingCount(response.tab_counts.pending);
  } catch (error) {
    if (seq !== requestSeq) return;
    rows.value = [];
    total.value = 0;
    errorMsg.value = getErrorMessage(error, "审核任务加载失败");
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

function search() {
  if (page.value !== 1) page.value = 1;
  else void load();
}

function resetFilters() {
  keyword.value = "";
  sourceKind.value = "";
  search();
}

function switchTab(key: WorkflowTaskTab) {
  if (tab.value === key) return;
  tab.value = key;
  selection.value = [];
  batchFailures.value = [];
  search();
}

watch([page, pageSize], () => {
  void load();
});

function summaryOf(row: WorkflowInstanceSummary) {
  return readBatchSummary(row.summary);
}

function sampleText(row: WorkflowInstanceSummary) {
  const names = summaryOf(row).sample_names;
  if (names.length === 0) return "";
  const count = row.counts.total;
  return count > names.length ? `包含：${names.join("、")} 等共 ${count} 款` : `包含：${names.join("、")}`;
}

function canSelect(row: WorkflowInstanceSummary) {
  return row.can_review && Boolean(row.current_task_id) && row.status === "pending";
}

function onSelectionChange(value: WorkflowInstanceSummary[]) {
  selection.value = value;
}

function openDrawer(row: WorkflowInstanceSummary) {
  drawerInstanceId.value = row.id;
}

async function onDrawerUpdated() {
  await Promise.all([load(), workflow.refreshPendingCount()]);
}

const selectedTaskIds = computed(() => selection.value
  .filter(canSelect)
  .map((row) => row.current_task_id as string));

function describeFailures(result: BatchTaskActionResponse) {
  const titleByTask = new Map(rows.value.map((row) => [row.current_task_id, row.title]));
  batchFailures.value = result.failed.map((failure) => ({
    title: titleByTask.get(failure.task_id) ?? failure.task_id,
    message: failure.message,
  }));
}

async function runBatchAction(action: "approve" | "reject") {
  const taskIds = selectedTaskIds.value;
  if (taskIds.length === 0) return;
  let comment: string | null = null;
  try {
    if (action === "reject") {
      const result = await ElMessageBox.prompt(
        `将整批驳回选中的 ${taskIds.length} 个批次，批次内全部待审产品都会被驳回。`,
        "批量整批驳回",
        {
          confirmButtonText: "确认驳回",
          cancelButtonText: "取消",
          inputType: "textarea",
          inputPlaceholder: "必填：填写驳回原因",
          inputValidator: (value: string) => (value && value.trim() ? true : "请填写驳回原因"),
          type: "warning",
        },
      );
      comment = result.value.trim();
    } else {
      await ElMessageBox.confirm(
        `将整批通过选中的 ${taskIds.length} 个批次，批次内全部待审产品都会流转到下一节点或上架。`,
        "批量整批通过",
        { confirmButtonText: "确认通过", cancelButtonText: "取消", type: "warning" },
      );
    }
  } catch {
    return;
  }
  batchSubmitting.value = true;
  batchFailures.value = [];
  try {
    const result = await batchWorkflowTaskAction({ task_ids: taskIds, action, comment });
    describeFailures(result);
    const verb = action === "approve" ? "通过" : "驳回";
    if (result.failed.length === 0) ElMessage.success(`已${verb} ${result.succeeded.length} 个批次`);
    else ElMessage.warning(`${verb}成功 ${result.succeeded.length} 个，失败 ${result.failed.length} 个`);
    selection.value = [];
    await Promise.all([load(), workflow.refreshPendingCount()]);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "批量操作失败");
  } finally {
    batchSubmitting.value = false;
  }
}

onMounted(() => {
  void load();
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
      <div class="status-tabs">
        <button
          v-for="item in statusTabs"
          :key="item.key"
          type="button"
          class="status-tab"
          :class="{ active: tab === item.key }"
          :data-tab="item.key"
          @click="switchTab(item.key)"
        >
          {{ item.label }}
          <span class="tab-count">{{ tabCounts[item.key] }}</span>
        </button>
      </div>
      <div class="filter-bar">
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
        <el-button @click="resetFilters">重置</el-button>
      </div>
    </section>

    <section class="content-panel">
      <div v-if="tab === 'pending' && selectedTaskIds.length > 0" class="batch-bar" data-field="batch-bar">
        <span>已选中 <strong>{{ selectedTaskIds.length }}</strong> 个待审核批次</span>
        <el-button
          type="success"
          size="small"
          :loading="batchSubmitting"
          data-action="batch-approve"
          @click="runBatchAction('approve')"
        >
          批量整批通过
        </el-button>
        <el-button
          type="danger"
          size="small"
          :disabled="batchSubmitting"
          data-action="batch-reject"
          @click="runBatchAction('reject')"
        >
          批量整批驳回
        </el-button>
      </div>
      <el-alert
        v-if="batchFailures.length > 0"
        type="warning"
        show-icon
        class="batch-failures"
        title="以下批次处理失败"
        @close="batchFailures = []"
      >
        <ul class="failure-list">
          <li v-for="failure in batchFailures" :key="failure.title">{{ failure.title }}：{{ failure.message }}</li>
        </ul>
      </el-alert>

      <el-table
        :data="rows"
        v-loading="loading"
        class="data-table"
        empty-text="暂无符合条件的审核批次"
        row-key="id"
        style="width: 100%"
        @selection-change="onSelectionChange"
      >
        <el-table-column
          v-if="tab === 'pending'"
          type="selection"
          width="40"
          :selectable="canSelect"
        />
        <el-table-column label="审批批次" min-width="260">
          <template #default="{ row }">
            <div class="batch-title-line">
              <span class="code-text">{{ summaryOf(row).batch_no || "-" }}</span>
              <span v-if="summaryOf(row).source_kind" class="source-chip">
                {{ SOURCE_KIND_LABELS[summaryOf(row).source_kind!] }}
              </span>
            </div>
            <div class="cell-main">{{ row.title }}</div>
            <div v-if="sampleText(row)" class="cell-sub">{{ sampleText(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="明细统计" width="170">
          <template #default="{ row }">
            <div>共 <strong>{{ row.counts.total }}</strong> 款</div>
            <div class="cell-sub">
              <template v-if="row.status === 'pending'">
                待审 {{ row.counts.pending }} 款<template v-if="row.counts.rejected > 0"> · 已驳回 {{ row.counts.rejected }} 款</template>
              </template>
              <template v-else>通过 {{ row.counts.approved }} 款 · 驳回 {{ row.counts.rejected }} 款</template>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="供应商 / 发起人" min-width="160">
          <template #default="{ row }">
            <div>{{ summaryOf(row).source_party_name || "运营方自建" }}</div>
            <div class="cell-sub">发起人：{{ row.applicant_name || "-" }}</div>
          </template>
        </el-table-column>
        <el-table-column label="审批节点与状态" min-width="220">
          <template #default="{ row }">
            <span :class="['status-tag', INSTANCE_STATUS_META[row.status as keyof typeof INSTANCE_STATUS_META].tone]">
              {{ INSTANCE_STATUS_META[row.status as keyof typeof INSTANCE_STATUS_META].label }}
            </span>
            <div v-if="row.status === 'pending'" class="cell-sub">
              节点 {{ row.current_step_order }}/{{ row.total_steps }}：{{ row.current_node_name || "-" }}（{{ assigneeCaption(row.current_assignee_role_name, row.assignee_mode, row.current_assignee_user_names) }}）
            </div>
            <div v-if="row.status === 'pending' && row.assignee_mode === 'fallback'" class="cell-sub reject-text">
              指定人员已失效，已放开给整个角色
            </div>
            <div v-else-if="row.reject_reason" class="cell-sub reject-text">{{ row.reject_reason }}</div>
          </template>
        </el-table-column>
        <el-table-column label="提交时间" width="150">
          <template #default="{ row }">
            <div>{{ formatDateTime(row.submitted_at) }}</div>
            <div v-if="row.completed_at" class="cell-sub">完成 {{ formatDateTime(row.completed_at) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              :data-action="canSelect(row) ? 'review' : 'view'"
              @click="openDrawer(row)"
            >
              {{ canSelect(row) ? "审核" : "查看" }}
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
    </section>

    <BatchReviewDrawer
      :instance-id="drawerInstanceId"
      @close="drawerInstanceId = null"
      @updated="onDrawerUpdated"
    />
  </div>
</template>

<style scoped>
.batch-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  margin-bottom: 12px;
  border-radius: var(--radius-card);
  background: var(--color-primary-light);
  font-size: var(--font-size-body);
  color: var(--color-text-primary);
}
.batch-failures {
  margin-bottom: 12px;
}
.failure-list {
  margin: 4px 0 0;
  padding-left: 18px;
}
.batch-title-line {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 2px;
}
.source-chip {
  padding: 0 6px;
  border-radius: var(--radius-tag);
  background: var(--color-bg-subtle);
  font-size: var(--font-size-badge);
  color: var(--color-text-secondary);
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
