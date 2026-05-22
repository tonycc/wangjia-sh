<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">运营概览</h1>
        <div class="page-subtitle">按 MVP 链路聚合渲染任务、转化线索、接口健康和风格模板启用状态。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadDashboard">刷新数据</el-button>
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
        <div class="metric-extra">{{ metric.extra }}</div>
      </div>
    </div>

    <div class="dashboard-grid">
      <div class="content-panel">
        <div class="panel-heading">
          <div class="panel-title">最近渲染任务</div>
          <el-tag effect="plain" type="info">任务状态分布</el-tag>
        </div>
        <el-table :data="jobs.slice(0, 6)" empty-text="暂无渲染任务" size="small" class="data-table">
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
          <el-table-column label="失败摘要" min-width="160">
            <template #default="{ row }">{{ row.failure_summary || "无" }}</template>
          </el-table-column>
        </el-table>
      </div>

      <div class="content-panel">
        <div class="panel-heading">
          <div class="panel-title">最近咨询线索</div>
          <el-tag effect="plain" type="success">手机号脱敏</el-tag>
        </div>
        <el-table :data="leads.slice(0, 6)" empty-text="暂无咨询线索" size="small" class="data-table">
          <el-table-column prop="contact_name" label="联系人" width="120" />
          <el-table-column label="手机号" width="150">
            <template #default="{ row }">
              <span class="sensitive-text">{{ maskPhone(row.phone) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="city" label="城市" width="110" />
          <el-table-column label="跟进状态" width="120">
            <template #default="{ row }">
              <el-tag effect="plain" type="info">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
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
  { extra: "MVP 当前列表返回总量", label: "今日任务", value: jobs.value.length },
  { extra: "状态为成功的渲染任务", label: "成功任务", value: countJobs("SUCCEEDED") },
  { extra: "可先交付部分房间效果", label: "部分成功", value: countJobs("PARTIAL_READY") },
  { extra: "需要排查或人工恢复", label: "失败任务", value: countJobs("FAILED") },
  { extra: "小程序咨询表单提交量", label: "转化线索", value: leads.value.length },
  { extra: "正在小程序展示的模板", label: "启用风格", value: styles.value.filter((style) => style.enabled).length },
  { extra: errors.value.length > 0 ? "有接口加载失败" : "列表接口可访问", label: "接口健康", value: errors.value.length > 0 ? "需关注" : "正常" },
  { extra: "失败场景重试入口在详情页", label: "失败场景", value: jobs.value.reduce((total, job) => total + job.failed_scene_count, 0) },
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
    QUEUED: "排队中",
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
  if (status === "QUEUED" || status === "RENDERING") {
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
}
</style>
