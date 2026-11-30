<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantitySheetListItem } from "../../quantity/quantity.types";
import { useLocalPagination } from "../../composables/useLocalPagination";
import QuantityExportModal from "./QuantityExportModal.vue";

const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const keyword = ref("");
const appliedKeyword = ref("");
const statusFilter = ref<string>("all");
const pendingOnly = ref(false);
const canReadPrices = computed(
  () =>
    identity.hasPermission("quantity:price:read")
    && (identity.roles.length === 0 || identity.roles.includes("project-ops")),
);
const canExport = computed(() => identity.hasPermission("quantity:export"));

const exportModalVisible = ref(false);
const exportTarget = ref<QuantitySheetListItem | null>(null);

const statusTabs = [
  { key: "all", label: "全部" },
  { key: "draft", label: "草稿" },
  { key: "published", label: "已发布" },
] as const;

// 按运营版本状态在前端二次过滤：keyword 由真实数据仓库筛选，切 tab/开关不重新请求，计数也更准。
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
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedSheets,
} = useLocalPagination(displayedSheets, [appliedKeyword, statusFilter, pendingOnly]);

function statusCount(key: string): number {
  if (key === "all") return store.sheets.length;
  return store.sheets.filter((sheet) => sheet.latest_operation_status === key).length;
}

function search() {
  appliedKeyword.value = keyword.value.trim();
  void store.loadSheets({
    keyword: appliedKeyword.value || undefined,
  });
}

function resetSearch() {
  keyword.value = "";
  statusFilter.value = "all";
  pendingOnly.value = false;
  search();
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

function formatShanghaiDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.replace("T", " ").replace("Z", "").slice(0, 16);
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

function formatDateTime(value?: string | null) {
  return value ? formatShanghaiDateTime(value) : "未推送";
}

function formatUpdatedTime(value?: string | null) {
  return value ? formatShanghaiDateTime(value) : "—";
}

function formatVersion(value?: number | null) {
  return value != null ? `V${value}` : "未生成";
}

function goDetail(id: string) {
  void router.push(`/supply/quantities/${encodeURIComponent(id)}`);
}

function goVersions(id: string) {
  void router.push(`/supply/quantities/${encodeURIComponent(id)}/versions`);
}

function openExport(row: QuantitySheetListItem) {
  exportTarget.value = row;
  exportModalVisible.value = true;
}

onMounted(search);
</script>

<template>
  <div class="ops-page">
    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />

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
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索项目名称或编号"
          style="width: 240px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="resetSearch">重置</el-button>
        <el-button :loading="store.listLoading" @click="search">刷新</el-button>
        <div class="filter-divider"></div>
        <el-checkbox v-model="pendingOnly">仅待处理</el-checkbox>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        v-loading="store.listLoading"
        :data="pagedSheets"
        class="data-table"
        empty-text="暂无算量单"
        size="small"
        style="width: 100%"
      >
        <el-table-column label="项目" min-width="210">
          <template #default="{ row }">
            <div class="project-cell">
              <span class="project-name ellipsis-cell" :title="row.name">{{ row.name }}</span>
              <span class="code-text ellipsis-cell" :title="row.project_code">{{ row.project_code }}</span>
              <span
                v-if="row.linked_design_name"
                class="code-text ellipsis-cell"
                :title="`关联方案 ${row.linked_design_name}`"
              >关联方案 {{ row.linked_design_name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="当前模型版本 / 运营版本" min-width="180">
          <template #default="{ row }">
            <div class="stack-cell">
              <span class="nowrap-cell">模型 {{ formatVersion(row.latest_model_version_no) }}</span>
              <span class="operation-version-row nowrap-cell">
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
        <el-table-column label="匹配进度" min-width="175">
          <template #default="{ row }">
            <div class="match-cell">
              <div class="match-text nowrap-cell">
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
        <el-table-column v-if="canReadPrices" label="方案总价" min-width="105" align="right">
          <template #default="{ row }">
            <span class="nowrap-cell numeric-cell">{{ formatAmount(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="最近推送" min-width="155">
          <template #default="{ row }">
            <div class="stack-cell">
              <span class="nowrap-cell numeric-cell">{{ formatDateTime(row.last_synced_at) }}</span>
              <span class="nowrap-cell numeric-cell">更新 {{ formatUpdatedTime(row.updated_at) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="205" fixed="right">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" size="small" @click="goDetail(row.id)">查看详情</el-button>
              <el-button link type="primary" size="small" data-action="versions" @click="goVersions(row.id)">版本管理</el-button>
              <el-button
                v-if="canExport"
                link
                type="primary"
                size="small"
                data-action="exports"
                @click="openExport(row)"
              >导出</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 条</span>
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>

    <QuantityExportModal
      v-model:visible="exportModalVisible"
      :sheet-id="exportTarget?.id || ''"
      :sheet-name="exportTarget?.name"
      :project-code="exportTarget?.project_code"
    />
  </div>
</template>

<style scoped>
.project-cell {
  display: grid;
  gap: 3px;
  min-width: 0;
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
  color: var(--color-danger);
  font-size: var(--font-size-badge);
}

.match-rate {
  font-size: var(--font-size-badge);
  color: var(--color-text-secondary);
  font-variant-numeric: tabular-nums;
}

.project-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.nowrap-cell {
  white-space: nowrap;
}

.numeric-cell {
  font-variant-numeric: tabular-nums;
}

.ellipsis-cell {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.data-table :deep(.el-table__header-wrapper th .cell) {
  white-space: nowrap;
}

.operation-actions {
  display: inline-flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 12px;
  white-space: nowrap;
}

.operation-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}
</style>
