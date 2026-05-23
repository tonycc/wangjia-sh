<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">渲染任务</h1>
        <div class="page-subtitle">监控所有渲染任务状态、场景完成数量、耗时、结果入口和失败摘要。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadJobs">刷新任务</el-button>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">筛选条件</div>
        <div class="status-note">按任务状态和失败场景快速定位排查对象。</div>
      </div>
      <div class="filter-bar">
        <el-select v-model="statusFilter" clearable placeholder="任务状态" style="width: 180px">
          <el-option v-for="status in statusOptions" :key="status" :label="getStatusText(status)" :value="status" />
        </el-select>
        <el-checkbox v-model="failedOnly">仅看失败场景</el-checkbox>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="jobs-alert" />

    <div class="content-panel">
      <el-table :data="filteredJobs" empty-text="暂无渲染任务" stripe class="data-table">
        <el-table-column label="任务 ID" min-width="150">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/render-jobs/${row.id}`">{{ row.id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="任务状态" width="100">
          <template #default="{ row }">
            <el-tag :type="getStatusType(row.status)" effect="plain">{{ getStatusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="用户" min-width="100">
          <template #default="{ row }">
            <span class="sensitive-text">{{ row.user_id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="风格" min-width="90">
          <template #default="{ row }">{{ row.style_template?.name ?? "未返回" }}</template>
        </el-table-column>
        <el-table-column label="场景" width="70">
          <template #default="{ row }">{{ row.completed_scene_count }}/{{ row.scenes?.length ?? 0 }}</template>
        </el-table-column>
        <el-table-column prop="failed_scene_count" label="失败" width="60" />
        <el-table-column label="创建时间" min-width="150">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="更新时间" min-width="150">
          <template #default="{ row }">{{ formatDateTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="耗时" width="100">
          <template #default="{ row }">{{ formatDuration(row.created_at, row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="结果入口" min-width="120">
          <template #default="{ row }">
            <el-link
              v-if="getResultAssetUrl(row)"
              :href="getResultAssetUrl(row)"
              target="_blank"
              type="primary"
              :underline="false"
            >
              查看结果
            </el-link>
            <span v-else class="muted">暂无结果</span>
          </template>
        </el-table-column>
        <el-table-column label="失败摘要" min-width="130">
          <template #default="{ row }">{{ row.failure_summary || "无" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="70">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row.id)">查看详情</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import {
  getErrorMessage,
  listAdminRenderJobs,
  type RenderAsset,
  type RenderJob,
  type RenderJobStatus,
} from "../../api/client";

const router = useRouter();
const jobs = ref<RenderJob[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const statusFilter = ref<RenderJobStatus | "">("");
const failedOnly = ref(false);

const statusOptions: RenderJobStatus[] = [
  "CREATED",
  "PLAN_RESOLVED",
  "STRUCTURE_READY",
  "QUEUED",
  "RENDERING",
  "PARTIAL_READY",
  "SUCCEEDED",
  "FAILED",
  "EXPIRED",
];

const filteredJobs = computed(() => {
  return jobs.value.filter((job) => {
    const matchesStatus = !statusFilter.value || job.status === statusFilter.value;
    const matchesFailure = !failedOnly.value || job.failed_scene_count > 0;
    return matchesStatus && matchesFailure;
  });
});

function getStatusText(status: RenderJobStatus): string {
  const textMap: Record<RenderJobStatus, string> = {
    CREATED: "已创建",
    EXPIRED: "已过期",
    FAILED: "失败",
    PARTIAL_READY: "部分成功",
    PLAN_RESOLVED: "户型已解析",
    QUEUED: "排队中",
    RENDERING: "生成中",
    STRUCTURE_READY: "结构就绪",
    SUCCEEDED: "成功",
  };
  return textMap[status];
}

function getStatusType(status: RenderJobStatus): "danger" | "info" | "primary" | "success" | "warning" {
  if (status === "SUCCEEDED") {
    return "success";
  }
  if (status === "FAILED" || status === "EXPIRED") {
    return "danger";
  }
  if (status === "PARTIAL_READY") {
    return "warning";
  }
  if (status === "QUEUED" || status === "RENDERING") {
    return "primary";
  }
  return "info";
}

function openDetail(jobId: string): void {
  void router.push(`/render-jobs/${jobId}`);
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "未返回";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "未返回";
  }

  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatDuration(start: string | null | undefined, end: string | null | undefined): string {
  if (!start || !end) {
    return "未返回";
  }

  const startTime = new Date(start).getTime();
  const endTime = new Date(end).getTime();
  if (Number.isNaN(startTime) || Number.isNaN(endTime) || endTime < startTime) {
    return "未返回";
  }

  const totalSeconds = Math.floor((endTime - startTime) / 1000);
  if (totalSeconds < 60) {
    return `${totalSeconds} 秒`;
  }

  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes < 60) {
    return `${minutes} 分 ${seconds} 秒`;
  }

  const hours = Math.floor(minutes / 60);
  return `${hours} 小时 ${minutes % 60} 分`;
}

function isPreviewableImage(imageUrl: string): boolean {
  return /^(https?:\/\/|data:image\/|\/)/.test(imageUrl);
}

function getResultAsset(job: RenderJob): RenderAsset | null {
  return (
    job.scenes
      ?.flatMap((scene) => scene.assets ?? [])
      .find((asset) => isPreviewableImage(asset.image_url)) ?? null
  );
}

function getResultAssetUrl(job: RenderJob): string | undefined {
  return getResultAsset(job)?.image_url;
}

async function loadJobs(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    jobs.value = await listAdminRenderJobs();
  } catch (error) {
    jobs.value = [];
    errorMessage.value = getErrorMessage(error, "渲染任务加载失败");
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  void loadJobs();
});
</script>

<style scoped>
.jobs-alert {
  margin-bottom: 14px;
}
</style>
