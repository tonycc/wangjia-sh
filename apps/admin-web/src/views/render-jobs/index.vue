<template>
  <section>
    <h1 class="page-title">渲染任务</h1>
    <div class="page-subtitle">监控所有渲染任务状态、场景完成数量和失败摘要。</div>

    <div class="toolbar">
      <el-select v-model="statusFilter" clearable placeholder="任务状态" style="width: 180px">
        <el-option v-for="status in statusOptions" :key="status" :label="getStatusText(status)" :value="status" />
      </el-select>
      <el-button type="primary" :loading="loading" @click="loadJobs">刷新</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="jobs-alert" />

    <div class="content-panel">
      <el-table :data="filteredJobs" empty-text="暂无渲染任务" stripe>
        <el-table-column label="任务 ID" min-width="220">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/render-jobs/${row.id}`">{{ row.id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="130">
          <template #default="{ row }">
            <el-tag :type="getStatusType(row.status)" effect="plain">{{ getStatusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="用户" min-width="180">
          <template #default="{ row }">
            <span class="code-text">{{ row.user_id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="风格" min-width="140">
          <template #default="{ row }">{{ row.style_template?.name ?? "未返回" }}</template>
        </el-table-column>
        <el-table-column label="场景" width="120">
          <template #default="{ row }">{{ row.completed_scene_count }}/{{ row.scenes?.length ?? 0 }}</template>
        </el-table-column>
        <el-table-column prop="failed_scene_count" label="失败" width="90" />
        <el-table-column label="失败摘要" min-width="200">
          <template #default="{ row }">{{ row.failure_summary || "无" }}</template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row.id)">详情</el-button>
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
  type RenderJob,
  type RenderJobStatus,
} from "../../api/client";

const router = useRouter();
const jobs = ref<RenderJob[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const statusFilter = ref<RenderJobStatus | "">("");

const statusOptions: RenderJobStatus[] = [
  "CREATED",
  "PLAN_RESOLVED",
  "STRUCTURE_READY",
  "RENDERING",
  "PARTIAL_READY",
  "SUCCEEDED",
  "FAILED",
  "EXPIRED",
];

const filteredJobs = computed(() => {
  if (!statusFilter.value) {
    return jobs.value;
  }

  return jobs.value.filter((job) => job.status === statusFilter.value);
});

function getStatusText(status: RenderJobStatus): string {
  const textMap: Record<RenderJobStatus, string> = {
    CREATED: "已创建",
    EXPIRED: "已过期",
    FAILED: "失败",
    PARTIAL_READY: "部分成功",
    PLAN_RESOLVED: "户型已解析",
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
  if (status === "RENDERING") {
    return "primary";
  }
  return "info";
}

function openDetail(jobId: string): void {
  void router.push(`/render-jobs/${jobId}`);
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
