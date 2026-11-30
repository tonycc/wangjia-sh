<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantitySyncRecord } from "../../quantity/quantity.types";
import { useLocalPagination } from "../../composables/useLocalPagination";

const identity = useIdentityStore();
const store = useQuantityStore();
const router = useRouter();
const keyword = ref("");
const appliedKeyword = ref("");
const statusFilter = ref<string>("all");

const canReadQuantity = computed(() => identity.hasPermission("quantity:read"));

const statusTabs = [
  { key: "all", label: "全部" },
  { key: "success", label: "成功" },
  { key: "failed", label: "失败" },
] as const;

// 状态在前端二次过滤：keyword 由后端检索，切 tab 不重新请求，计数也更准。
const displayedRecords = computed<QuantitySyncRecord[]>(() => {
  return store.syncRecords.filter((record) => {
    const matchStatus = statusFilter.value === "all" || record.status === statusFilter.value;
    return matchStatus;
  });
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedRecords,
} = useLocalPagination(displayedRecords, [appliedKeyword, statusFilter]);

function statusCount(key: string): number {
  if (key === "all") return store.syncRecords.length;
  return store.syncRecords.filter((record) => record.status === key).length;
}

function search() {
  appliedKeyword.value = keyword.value.trim();
  void store.loadSyncRecords({ keyword: appliedKeyword.value || undefined });
}

function resetSearch() {
  keyword.value = "";
  statusFilter.value = "all";
  search();
}

function statusTag(status: string): { type: "success" | "danger"; label: string } {
  return status === "success"
    ? { type: "success", label: "成功" }
    : { type: "danger", label: "失败" };
}

function formatDateTime(value?: string | null) {
  if (!value) return "—";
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

function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

function viewPayload(record: QuantitySyncRecord) {
  void router.push(`/supply/quantities/sync-records/${encodeURIComponent(record.id)}`);
}

function gotoSheet(record: QuantitySyncRecord) {
  if (record.sheet_id && canReadQuantity.value) {
    void router.push({
      path: `/supply/quantities/${encodeURIComponent(record.sheet_id)}`,
      query: { from: "sync-records" },
    });
  }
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
          placeholder="搜索项目编号、设计名称或设计师账号"
          style="width: 280px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="resetSearch">重置</el-button>
        <el-button :loading="store.syncRecordsLoading" @click="search">刷新</el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        v-loading="store.syncRecordsLoading"
        :data="pagedRecords"
        class="data-table"
        empty-text="暂无同步记录"
        size="small"
        style="width: 100%"
      >
        <el-table-column label="推送时间" width="155">
          <template #default="{ row }">
            <span class="nowrap-cell numeric-cell">{{ formatDateTime(row.synced_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="项目" min-width="200">
          <template #default="{ row }">
            <div class="project-cell">
              <span class="code-text ellipsis-cell" :title="row.project_code">{{ row.project_code }}</span>
              <span class="design-name ellipsis-cell" :title="row.payload.design_name">{{ row.payload.design_name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="设计师账号" min-width="140">
          <template #default="{ row }">
            <span class="ellipsis-cell" :title="row.designer_account || ''">{{ row.designer_account || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="模型版本号" min-width="115">
          <template #default="{ row }">
            <span class="ellipsis-cell" :title="row.model_version_no || ''">{{ row.model_version_no || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="更新内容" min-width="180">
          <template #default="{ row }">
            <span
              v-if="row.update_content"
              class="ellipsis-cell"
              :title="row.update_content"
            >{{ row.update_content }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="84">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status).type" disable-transitions>
              {{ statusTag(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="组件数" width="84">
          <template #default="{ row }">
            <span class="nowrap-cell numeric-cell">{{ row.component_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="处理耗时" width="96">
          <template #default="{ row }">
            <span class="nowrap-cell numeric-cell">{{ formatDuration(row.duration_ms) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="statusFilter !== 'success'" label="异常信息" min-width="200">
          <template #default="{ row }">
            <div v-if="row.status === 'failed'" class="error-cell">
              <span class="error-code ellipsis-cell" :title="row.error_code || 'UNKNOWN_ERROR'">{{ row.error_code || "UNKNOWN_ERROR" }}</span>
              <span
                class="error-message ellipsis-cell"
                :title="row.error_message || '未提供异常说明'"
              >{{ row.error_message || "未提供异常说明" }}</span>
            </div>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="185" fixed="right">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" size="small" data-action="view-payload" @click="viewPayload(row)">查看详情</el-button>
              <el-button
                v-if="row.sheet_id && canReadQuantity"
                link
                type="primary"
                size="small"
                data-action="goto-sheet"
                @click="gotoSheet(row)"
              >查看算量单</el-button>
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
  </div>
</template>

<style scoped>
.project-cell {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.design-name {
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

.error-cell {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.error-code {
  color: var(--color-danger);
  font-weight: var(--font-weight-title);
  font-size: var(--font-size-caption);
}

.error-message {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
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
