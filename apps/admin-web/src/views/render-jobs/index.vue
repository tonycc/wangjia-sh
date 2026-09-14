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
        <el-input v-model="search" placeholder="搜索用户 ID / 任务 ID" clearable style="width: 280px" size="small" />
        <el-select v-model="modelFilter" placeholder="模型版本" clearable size="small" style="width: 180px">
          <el-option v-for="value in modelOptions" :key="value" :label="value" :value="value" />
        </el-select>
        <el-select v-model="recipeFilter" placeholder="输入配方" clearable size="small" style="width: 210px">
          <el-option v-for="value in recipeOptions" :key="value" :label="value" :value="value" />
        </el-select>
        <el-select v-model="roomFilter" placeholder="房间类型" clearable size="small" style="width: 140px">
          <el-option v-for="value in roomOptions" :key="value" :label="value" :value="value" />
        </el-select>
        <el-select v-model="structureTypeFilter" placeholder="酷家乐类型" clearable size="small" style="width: 160px">
          <el-option v-for="value in structureTypeOptions" :key="value" :label="value" :value="value" />
        </el-select>
        <el-select v-model="styleFilter" placeholder="设计风格" clearable size="small" style="width: 160px">
          <el-option v-for="item in styleOptions" :key="item.id" :label="item.name" :value="item.id" />
        </el-select>
        <div class="filter-divider"></div>
        <el-checkbox v-model="failedOnly" size="small">仅失败</el-checkbox>
      </div>
      <div v-if="issueAggregates.length" class="issue-summary">
        <span class="issue-summary-label">Shadow 问题聚合</span>
        <span v-for="item in issueAggregates" :key="item.code" class="issue-chip">
          {{ item.code }} <strong>{{ item.count }}</strong>
        </span>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="pagedJobs" v-loading="loading" empty-text="暂无渲染任务" class="data-table" style="width: 100%">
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
        <el-table-column label="模型 / 输入" min-width="190">
          <template #default="{ row }">
            <div class="cell-two-line">
              <span>{{ getModelLabel(row) }}</span>
              <span class="muted">{{ row.input_profile?.input_recipe ?? "legacy_unknown" }}</span>
            </div>
          </template>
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
        <span class="footer-total">共 {{ total }} 条</span>
        <el-pagination
          v-if="total > 0"
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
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
  type RenderJob,
  type RenderJobStatus,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";

const router = useRouter();
const jobs = ref<RenderJob[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const statusFilter = ref("");
const failedOnly = ref(false);
const search = ref("");
const modelFilter = ref("");
const recipeFilter = ref("");
const roomFilter = ref("");
const structureTypeFilter = ref("");
const styleFilter = ref("");

const statusTabs = [
  { key: "", label: "全部" },
  { key: "QUEUED", label: "排队中" },
  { key: "RENDERING", label: "渲染中" },
  { key: "SUCCEEDED", label: "已完成" },
  { key: "FAILED", label: "失败" },
];

const filteredJobs = computed(() => {
  return jobs.value.filter((job: RenderJob) => {
    const matchStatus = !statusFilter.value || job.status === statusFilter.value;
    const matchFailure = !failedOnly.value || (job.failed_scene_count ?? 0) > 0;
    const s = search.value.trim().toLowerCase();
    const matchSearch = !s
      || job.id.toLowerCase().includes(s)
      || job.user_id.toLowerCase().includes(s);
    const matchModel = !modelFilter.value || getModelLabel(job) === modelFilter.value;
    const matchRecipe = !recipeFilter.value
      || job.input_profile?.input_recipe === recipeFilter.value;
    const matchRoom = !roomFilter.value
      || (job.scenes ?? []).some((scene) => scene.room_type === roomFilter.value);
    const matchStructureType = !structureTypeFilter.value
      || (job.input_profile?.kujiale_structure_types ?? []).includes(
        structureTypeFilter.value,
      );
    const matchStyle = !styleFilter.value
      || job.style_template?.id === styleFilter.value;
    return matchStatus
      && matchFailure
      && matchSearch
      && matchModel
      && matchRecipe
      && matchRoom
      && matchStructureType
      && matchStyle;
  });
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedJobs,
} = useLocalPagination(
  filteredJobs,
  [statusFilter, failedOnly, search, modelFilter, recipeFilter, roomFilter, structureTypeFilter, styleFilter],
);

const modelOptions = computed(() => sortedUnique(jobs.value.map(getModelLabel)));
const recipeOptions = computed(() => sortedUnique(
  jobs.value.map((job) => job.input_profile?.input_recipe ?? "legacy_unknown"),
));
const roomOptions = computed(() => sortedUnique(
  jobs.value.flatMap((job) => (job.scenes ?? []).map((scene) => scene.room_type)),
));
const structureTypeOptions = computed(() => sortedUnique(
  jobs.value.flatMap((job) => job.input_profile?.kujiale_structure_types ?? []),
));
const styleOptions = computed(() => {
  const values = new Map<string, string>();
  jobs.value.forEach((job) => {
    if (job.style_template?.id) {
      values.set(job.style_template.id, job.style_template.name);
    }
  });
  return [...values.entries()]
    .map(([id, name]) => ({ id, name }))
    .sort((left, right) => left.name.localeCompare(right.name, "zh-CN"));
});
const issueAggregates = computed(() => {
  const counts = new Map<string, number>();
  filteredJobs.value.forEach((job) => {
    (job.scenes ?? []).forEach((scene) => {
      (scene.shadow_quality?.issue_codes ?? []).forEach((code) => {
        counts.set(code, (counts.get(code) ?? 0) + 1);
      });
    });
  });
  return [...counts.entries()]
    .map(([code, count]) => ({ code, count }))
    .sort((left, right) => right.count - left.count || left.code.localeCompare(right.code));
});

function sortedUnique(values: string[]): string[] {
  return [...new Set(values.filter(Boolean))].sort((left, right) =>
    left.localeCompare(right, "zh-CN"),
  );
}

function getModelLabel(job: RenderJob): string {
  const profile = job.input_profile;
  if (!profile?.model_name) return "未记录";
  return profile.model_protocol
    ? `${profile.model_protocol} / ${profile.model_name}`
    : profile.model_name;
}

function getStatusCount(statusKey: string): number {
  if (!statusKey) return jobs.value.length;
  return jobs.value.filter((j: RenderJob) => j.status === statusKey).length;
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

function goDetail(row: RenderJob) {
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
.issue-summary { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding-top: 12px; }
.issue-summary-label { color: var(--color-text-muted); font-size: var(--font-size-caption); }
.issue-chip { padding: 4px 8px; border-radius: 6px; background: var(--color-bg-subtle); color: var(--color-text-secondary); font-family: var(--font-family-mono); font-size: var(--font-size-badge); }
.issue-chip strong { margin-left: 4px; color: var(--color-danger); }
</style>
