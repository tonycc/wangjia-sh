<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantitySyncRecord } from "../../quantity/quantity.types";

const store = useQuantityStore();
const router = useRouter();
const keyword = ref("");
const statusFilter = ref<string>("all");

const statusTabs = [
  { key: "all", label: "全部" },
  { key: "success", label: "成功" },
  { key: "failed", label: "失败" },
] as const;

// 状态在前端二次过滤：keyword 走 mock 检索，切 tab 不重新请求，计数也更准。
const displayedRecords = computed<QuantitySyncRecord[]>(() => {
  return store.syncRecords.filter((record) => {
    const matchStatus = statusFilter.value === "all" || record.status === statusFilter.value;
    return matchStatus;
  });
});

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
  return value ? value.replace("T", " ").replace("Z", "").slice(0, 16) : "—";
}

function formatDuration(ms: number): string {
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
        :data="displayedRecords"
        class="data-table"
        empty-text="暂无同步记录"
        size="small"
        style="width: 100%"
      >
        <el-table-column label="推送时间" min-width="150">
          <template #default="{ row }">{{ formatDateTime(row.synced_at) }}</template>
        </el-table-column>
        <el-table-column label="项目 / 设计" min-width="220">
          <template #default="{ row }">
            <div class="project-cell">
              <span class="code-text">{{ row.project_code }}</span>
              <span class="design-name">{{ row.payload.design_name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="模型版本" min-width="120">
          <template #default="{ row }">{{ row.model_source_version }}</template>
        </el-table-column>
        <el-table-column label="状态" min-width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status).type" disable-transitions>
              {{ statusTag(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="组件 / 面 / 部品" min-width="140">
          <template #default="{ row }">
            <span class="count-cell">{{ row.component_count }} / {{ row.face_count }} / {{ row.part_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="耗时" min-width="90">
          <template #default="{ row }">{{ formatDuration(row.duration_ms) }}</template>
        </el-table-column>
        <el-table-column label="异常信息" min-width="240">
          <template #default="{ row }">
            <div v-if="row.status === 'failed'" class="error-cell">
              <span class="error-code">{{ row.error_code }}</span>
              <span class="error-message">{{ row.error_message }}</span>
            </div>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" min-width="200" fixed="right">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" data-action="view-payload" @click="viewPayload(row)">查看原始数据</el-button>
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

.count-cell {
  color: var(--color-text-secondary);
  font-variant-numeric: tabular-nums;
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
}

.operation-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
}
</style>
