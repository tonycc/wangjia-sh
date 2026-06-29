<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />

    <div class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in statusTabs" :key="tab.key"
          class="status-tab"
          :class="{ active: statusFilter === tab.key }"
          @click="statusFilter = tab.key"
        >
          {{ tab.label }}
          <span class="tab-count">{{ getStatusCount(tab.key) }}</span>
        </button>
      </div>
      <div class="filter-bar">
        <el-input v-model="search" placeholder="搜索手机号 / 任务 ID" clearable style="width: 280px" size="small" />
        <div class="filter-divider"></div>
        <el-checkbox v-model="failedOnly" size="small">仅失败</el-checkbox>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="filteredJobs" v-loading="loading" empty-text="暂无渲染任务" class="data-table" style="width: 100%">
        <el-table-column label="ID" width="110">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/supply/admin/render-jobs/${row.id}`">
              #{{ row.id?.slice(0, 6) }}
            </router-link>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <span class="status-tag" :class="getJobStatusClass(row.status)">{{ getJobStatusText(row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="用户" min-width="140">
          <template #default="{ row }">
            <div class="cell-two-line">
              <span class="sensitive-text">{{ ((row as any).user_id || '—').slice(0, 12) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="风格" min-width="100">
          <template #default="{ row }">{{ row.style_template?.name ?? "—" }}</template>
        </el-table-column>
        <el-table-column label="场景" width="80">
          <template #default="{ row }">
            {{ row.completed_scene_count }}/{{ row.scenes?.length ?? 0 }}
            <span v-if="row.failed_scene_count" class="scene-failed">{{ row.failed_scene_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="时间" width="140">
          <template #default="{ row }">
            <div class="cell-two-line">
              <span>{{ formatDuration(row.created_at, row.updated_at) }}</span>
              <span class="muted">{{ formatRelative(row.created_at) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="goDetail(row)">查看详情</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="table-footer">
        <span class="footer-total">共 {{ filteredJobs.length }} 条</span>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  getErrorMessage,
  listAdminRenderJobs,
  type RenderJobListItem,
  type RenderJobStatus,
} from "../../api/client";

const router = useRouter();
const jobs = ref<RenderJobListItem[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const statusFilter = ref("");
const failedOnly = ref(false);
const search = ref("");

const statusTabs = [
  { key: "", label: "全部" },
  { key: "QUEUED", label: "排队中" },
  { key: "RENDERING", label: "渲染中" },
  { key: "SUCCEEDED", label: "已完成" },
  { key: "FAILED", label: "失败" },
];

const filteredJobs = computed(() => {
  return jobs.value.filter((job: RenderJobListItem) => {
    const matchStatus = !statusFilter.value || job.status === statusFilter.value;
    const matchFailure = !failedOnly.value || (job.failed_scene_count ?? 0) > 0;
    const s = search.value.trim().toLowerCase();
    const matchSearch = !s || job.id.toLowerCase().includes(s);
    return matchStatus && matchFailure && matchSearch;
  });
});

function getStatusCount(statusKey: string): number {
  if (!statusKey) return jobs.value.length;
  return jobs.value.filter((j: RenderJobListItem) => j.status === statusKey).length;
}

function getJobStatusText(status: RenderJobStatus): string {
  const map: Record<string, string> = {
    CREATED: "已创建", EXPIRED: "已过期", FAILED: "失败",
    PARTIAL_READY: "部分成功", PLAN_RESOLVED: "户型已解析", QUEUED: "排队中",
    RENDERING: "渲染中", STRUCTURE_READY: "结构就绪", SUCCEEDED: "成功",
  };
  return map[status] ?? status;
}

function getJobStatusClass(status: RenderJobStatus): string {
  if (status === "SUCCEEDED") return "success";
  if (status === "PARTIAL_READY") return "success";
  if (status === "FAILED" || status === "EXPIRED") return "failed";
  if (status === "QUEUED") return "pending";
  if (status === "RENDERING") return "processing";
  return "closed";
}

function goDetail(row: RenderJobListItem) {
  router.push(`/supply/admin/render-jobs/${row.id}`);
}

function formatDuration(start: string | null | undefined, end: string | null | undefined): string {
  if (!start || !end) return "—";
  const s = new Date(start).getTime(), e = new Date(end).getTime();
  if (Number.isNaN(s) || Number.isNaN(e)) return "—";
  const sec = Math.floor((e - s) / 1000);
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${sec % 60}s`;
  return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
}

function formatRelative(iso: string | null | undefined): string {
  if (!iso) return "—";
  const diff = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(diff) || diff < 0) return "—";
  if (diff < 60000) return "刚刚";
  if (diff < 3600000) return `${Math.floor(diff / 60000)}分钟前`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}小时前`;
  return `${Math.floor(diff / 86400000)}天前`;
}

async function loadJobs(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  try { jobs.value = await listAdminRenderJobs(); } catch (error) {
    jobs.value = [];
    errorMessage.value = getErrorMessage(error, "渲染任务加载失败");
  } finally { loading.value = false; }
}

onMounted(() => { void loadJobs(); });
</script>

<style scoped>
.scene-failed { color: var(--color-danger); margin-left: 2px; font-size: var(--font-size-badge); }
.scene-failed::before { content: '/'; color: var(--color-text-muted); }

.cell-two-line { display: flex; flex-direction: column; gap: 2px; font-size: var(--font-size-caption); }
</style>
