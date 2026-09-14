<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantitySyncRecord } from "../../quantity/quantity.types";
import { useLocalPagination } from "../../composables/useLocalPagination";

const store = useQuantityStore();
const router = useRouter();
const keyword = ref("");
const statusFilter = ref<string>("all");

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
} = useLocalPagination(displayedRecords, [keyword, statusFilter]);

function statusCount(key: string): number {
  if (key === "all") return store.syncRecords.length;
  return store.syncRecords.filter((record) => record.status === key).length;
}

function search() {
  void store.loadSyncRecords({ keyword: keyword.value || undefined });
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
  void router.push(`/supply/quantities/sync-records/${record.id}`);
}

function gotoSheet(record: QuantitySyncRecord) {
  if (record.sheet_id) {
    void router.push({
      path: `/supply/quantities/${record.sheet_id}`,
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
          placeholder="搜索项目编号或设计名称"
          style="width: 240px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-button type="primary" @click="search">查询</el-button>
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
        <el-table-column label="推送时间" min-width="150">
          <template #default="{ row }">{{ formatDateTime(row.synced_at) }}</template>
        </el-table-column>
        <el-table-column label="项目" min-width="220">
          <template #default="{ row }">
            <div class="project-cell">
              <span class="code-text">{{ row.project_code }}</span>
              <span class="design-name">{{ row.payload.design_name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="设计师账号" min-width="150">
          <template #default="{ row }">{{ row.designer_account || "—" }}</template>
        </el-table-column>
        <el-table-column label="模型版本号" min-width="120">
          <template #default="{ row }">{{ row.model_version_no || "—" }}</template>
        </el-table-column>
        <el-table-column label="更新内容" min-width="220">
          <template #default="{ row }">
            <span
              v-if="row.update_content"
              class="update-content"
              :title="row.update_content"
            >{{ row.update_content }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" min-width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status).type" disable-transitions>
              {{ statusTag(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="组件" min-width="100">
          <template #default="{ row }">组件 {{ row.component_count }}</template>
        </el-table-column>
        <el-table-column label="处理耗时" min-width="100">
          <template #default="{ row }">{{ formatDuration(row.duration_ms) }}</template>
        </el-table-column>
        <el-table-column label="异常信息" min-width="240">
          <template #default="{ row }">
            <div v-if="row.status === 'failed'" class="error-cell">
              <span class="error-code">{{ row.error_code || "UNKNOWN_ERROR" }}</span>
              <span
                class="error-message"
                :title="row.error_message || '未提供异常说明'"
              >{{ row.error_message || "未提供异常说明" }}</span>
            </div>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" min-width="200" fixed="right">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" data-action="view-payload" @click="viewPayload(row)">查看详情</el-button>
              <el-button
                v-if="row.sheet_id"
                link
                type="primary"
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
}

.design-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.counts-cell {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  font-variant-numeric: tabular-nums;
}

.update-content {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.error-cell {
  display: grid;
  gap: 2px;
}

.error-code {
  color: var(--color-danger);
  font-weight: var(--font-weight-title);
  font-size: var(--font-size-caption);
}

.error-message {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.operation-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
}
</style>
