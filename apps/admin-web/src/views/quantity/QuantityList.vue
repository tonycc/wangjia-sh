<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantitySheetListItem } from "../../quantity/quantity.types";

const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const keyword = ref("");
const statusFilter = ref<string>("all");
const pendingOnly = ref(false);
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));

const statusTabs = [
  { key: "all", label: "全部" },
  { key: "draft", label: "草稿" },
  { key: "published", label: "已发布" },
] as const;

// 按运营版本状态在前端二次过滤：keyword 仍走 mock 检索，切 tab/开关不重新请求，计数也更准。
// 同步失败是独立队列（按 project_code 索引、不挂在算量单下），不作为算量单列表的筛选维度。
const displayedSheets = computed<QuantitySheetListItem[]>(() => {
  return store.sheets.filter((sheet) => {
    const matchStatus = statusFilter.value === "all" || sheet.latest_operation_status === statusFilter.value;
    const matchPending = !pendingOnly.value
      || sheet.unmatched_part_count > 0
      || sheet.latest_operation_status === "draft";
    return matchStatus && matchPending;
  });
});

function statusCount(key: string): number {
  if (key === "all") return store.sheets.length;
  return store.sheets.filter((sheet) => sheet.latest_operation_status === key).length;
}

function search() {
  void store.loadSheets({
    keyword: keyword.value || undefined,
  });
}

function operationStatusTag(status?: string | null): { type: "info" | "success"; label: string } {
  return status === "published"
    ? { type: "success", label: "已发布" }
    : { type: "info", label: "草稿" };
}

function matchRateStatus(rate: number): "success" | "warning" | "exception" {
  if (rate >= 100) return "success";
  if (rate > 0) return "warning";
  return "exception";
}

// 总价兜底：未生成运营版本显示「未生成版本」；有版本但金额为空或为 0（部品未定价）显示「待计价」，避免把 0.00 当成真实总价。
function formatAmount(row: QuantitySheetListItem): string {
  if (row.latest_operation_version_no == null) return "未生成版本";
  const amount = Number(row.total_amount);
  if (!row.total_amount || Number.isNaN(amount) || amount <= 0) return "待计价";
  return row.total_amount;
}

function formatDateTime(value?: string | null) {
  return value ? value.replace("T", " ").slice(0, 16) : "未推送";
}

function formatUpdatedTime(value?: string | null) {
  return value ? value.replace("T", " ").slice(0, 16) : "—";
}

function formatVersion(value?: number | null) {
  return value != null ? `V${value}` : "未生成";
}

function formatModelSource(value?: string | null) {
  return value || "未标注来源";
}

onMounted(search);
</script>

<template>
  <div class="ops-page quantity-list-page">
    <section class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in statusTabs"
          :key="tab.key"
          class="status-tab"
          :class="{ active: statusFilter === tab.key }"
          @click="statusFilter = tab.key"
        >
          {{ tab.label }}
          <span class="tab-count">{{ statusCount(tab.key) }}</span>
        </button>
      </div>
      <div class="filter-row">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索项目名称或编号"
          style="width: 220px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button type="primary" @click="search">查询</el-button>
        <div class="filter-divider"></div>
        <el-checkbox v-model="pendingOnly">仅待处理</el-checkbox>
      </div>
    </section>

    <section class="content-panel">
      <el-alert
        v-if="store.error"
        :title="store.error"
        class="table-error"
        show-icon
        type="error"
      />
      <el-table
        v-loading="store.listLoading"
        :data="displayedSheets"
        class="data-table"
        empty-text="暂无算量单"
        size="small"
        style="width: 100%"
      >
        <el-table-column label="项目" min-width="220">
          <template #default="{ row }">
            <div class="project-cell">
              <span class="project-name">{{ row.name }}</span>
              <span class="code-text">{{ row.project_code }}</span>
              <span class="code-text">关联方案 {{ row.linked_design_name || "未关联方案" }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="当前模型版本 / 运营版本" min-width="180">
          <template #default="{ row }">
            <div class="stack-cell">
              <span>模型 {{ formatVersion(row.latest_model_version_no) }} · {{ formatModelSource(row.latest_model_source_version) }}</span>
              <span class="operation-version-row">
                运营 {{ formatVersion(row.latest_operation_version_no) }} ·
                <el-tag
                  v-if="row.latest_operation_status"
                  size="small"
                  :type="operationStatusTag(row.latest_operation_status).type"
                  disable-transitions
                >{{ operationStatusTag(row.latest_operation_status).label }}</el-tag>
                <span v-else>未生成</span>
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="匹配进度" min-width="180">
          <template #default="{ row }">
            <div class="match-cell">
              <div class="match-text">
                <span>已匹配 {{ row.matched_part_count }}/{{ row.part_count }}</span>
                <span v-if="row.unmatched_part_count > 0" class="match-pending">未匹配 {{ row.unmatched_part_count }}</span>
              </div>
              <el-progress
                :percentage="row.match_rate"
                :status="matchRateStatus(row.match_rate)"
                :stroke-width="6"
                :show-text="false"
              />
              <span class="match-rate">匹配率 {{ row.match_rate }}%</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="canReadPrices" label="方案总价" min-width="120">
          <template #default="{ row }">{{ formatAmount(row) }}</template>
        </el-table-column>
        <el-table-column label="最近推送" min-width="150">
          <template #default="{ row }">
            <div class="stack-cell">
              <span>{{ formatDateTime(row.last_synced_at) }}</span>
              <span>更新 {{ formatUpdatedTime(row.updated_at) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" min-width="280">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" @click="router.push(`/supply/quantities/${row.id}`)">查看详情</el-button>
              <el-button link type="primary" data-action="versions" @click="router.push(`/supply/quantities/${row.id}/versions`)">版本管理</el-button>
              <el-button link type="primary" data-action="exports" @click="router.push(`/supply/quantities/${row.id}/exports`)">导出管理</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.quantity-list-page {
  gap: var(--spacing-section);
}

.filter-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.status-tabs {
  display: flex;
  gap: 0;
  border-bottom: 1px solid var(--color-border);
}

.status-tab {
  padding: 8px 16px;
  border: none;
  background: none;
  font-size: 13px;
  color: #6B7280;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: color 0.15s, border-color 0.15s;
}

.status-tab:hover {
  color: #374151;
}

.status-tab.active {
  color: #111827;
  border-bottom-color: #111827;
}

.tab-count {
  font-size: 11px;
  background: #F3F4F6;
  padding: 1px 6px;
  border-radius: 10px;
  color: #6B7280;
}

.status-tab.active .tab-count {
  background: #111827;
  color: #fff;
}

.filter-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.filter-divider {
  width: 1px;
  height: 20px;
  background: var(--color-border);
}

.table-error {
  margin-bottom: 12px;
}

.project-cell {
  display: grid;
  gap: 3px;
}

.stack-cell {
  display: grid;
  gap: 4px;
  color: var(--color-text-secondary);
  line-height: 1.45;
}

.operation-version-row {
  display: flex;
  align-items: center;
  gap: 4px;
}

.match-cell {
  display: grid;
  gap: 4px;
}

.match-text {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--color-text-secondary);
}

.match-pending {
  color: #EF4444;
  font-size: 11px;
}

.match-rate {
  font-size: 11px;
  color: var(--color-text-secondary);
}

.project-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.operation-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
}
</style>
