<template>
  <section>
    <h1 class="page-title">Dashboard</h1>
    <div class="page-subtitle">汇总渲染任务、咨询线索和风格模板的 MVP 运营状态。</div>

    <div class="toolbar">
      <el-button type="primary" :loading="loading" @click="loadDashboard">刷新</el-button>
    </div>

    <el-alert
      v-for="error in errors"
      :key="error"
      :title="error"
      type="warning"
      show-icon
      :closable="false"
      class="dashboard-alert"
    />

    <div class="metric-grid">
      <div v-for="metric in metrics" :key="metric.label" class="metric-card">
        <div class="metric-label">{{ metric.label }}</div>
        <div class="metric-value">{{ metric.value }}</div>
      </div>
    </div>

    <div class="dashboard-grid">
      <div class="content-panel">
        <div class="panel-title">最近渲染任务</div>
        <el-table :data="jobs.slice(0, 6)" empty-text="暂无渲染任务" size="small">
          <el-table-column label="任务 ID" min-width="180">
            <template #default="{ row }">
              <router-link class="code-text" :to="`/render-jobs/${row.id}`">{{ row.id }}</router-link>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="120">
            <template #default="{ row }">
              <el-tag :type="getJobStatusType(row.status)" effect="plain">{{ getJobStatusText(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="完成/失败" width="120">
            <template #default="{ row }">{{ row.completed_scene_count }} / {{ row.failed_scene_count }}</template>
          </el-table-column>
        </el-table>
      </div>

      <div class="content-panel">
        <div class="panel-title">最近咨询线索</div>
        <el-table :data="leads.slice(0, 6)" empty-text="暂无咨询线索" size="small">
          <el-table-column prop="contact_name" label="联系人" width="120" />
          <el-table-column label="手机号" width="150">
            <template #default="{ row }">{{ maskPhone(row.phone) }}</template>
          </el-table-column>
          <el-table-column prop="city" label="城市" width="110" />
          <el-table-column prop="status" label="状态" width="100" />
        </el-table>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  getErrorMessage,
  listAdminLeads,
  listAdminRenderJobs,
  listStyleTemplates,
  type ConsultLead,
  type RenderJob,
  type RenderJobStatus,
  type StyleTemplate,
} from "../../api/client";

const jobs = ref<RenderJob[]>([]);
const leads = ref<ConsultLead[]>([]);
const styles = ref<StyleTemplate[]>([]);
const errors = ref<string[]>([]);
const loading = ref(false);

const metrics = computed(() => [
  { label: "任务总数", value: jobs.value.length },
  { label: "成功任务", value: countJobs("SUCCEEDED") },
  { label: "部分成功", value: countJobs("PARTIAL_READY") },
  { label: "失败任务", value: countJobs("FAILED") },
  { label: "咨询线索", value: leads.value.length },
  { label: "启用风格", value: styles.value.filter((style) => style.enabled).length },
  { label: "失败场景", value: jobs.value.reduce((total, job) => total + job.failed_scene_count, 0) },
  { label: "完成场景", value: jobs.value.reduce((total, job) => total + job.completed_scene_count, 0) },
]);

function countJobs(status: RenderJobStatus): number {
  return jobs.value.filter((job) => job.status === status).length;
}

function getJobStatusText(status: RenderJobStatus): string {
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

function getJobStatusType(status: RenderJobStatus): "danger" | "info" | "primary" | "success" | "warning" {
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

function maskPhone(phone: string): string {
  return phone.length === 11 ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
}

async function loadDashboard(): Promise<void> {
  loading.value = true;
  errors.value = [];

  const [jobsResult, leadsResult, stylesResult] = await Promise.allSettled([
    listAdminRenderJobs(),
    listAdminLeads(),
    listStyleTemplates(),
  ]);

  if (jobsResult.status === "fulfilled") {
    jobs.value = jobsResult.value;
  } else {
    jobs.value = [];
    errors.value.push(`渲染任务加载失败：${getErrorMessage(jobsResult.reason)}`);
  }

  if (leadsResult.status === "fulfilled") {
    leads.value = leadsResult.value;
  } else {
    leads.value = [];
    errors.value.push(`线索加载失败：${getErrorMessage(leadsResult.reason)}`);
  }

  if (stylesResult.status === "fulfilled") {
    styles.value = stylesResult.value;
  } else {
    styles.value = [];
    errors.value.push(`风格模板加载失败：${getErrorMessage(stylesResult.reason)}`);
  }

  loading.value = false;
}

onMounted(() => {
  void loadDashboard();
});
</script>

<style scoped>
.dashboard-alert {
  margin-bottom: 12px;
}

.dashboard-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin-top: 18px;
}

.panel-title {
  margin-bottom: 14px;
  font-size: 16px;
  font-weight: 700;
}
</style>
