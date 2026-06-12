<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">用户详情</h1>
      </div>
      <el-button @click="goBack">返回列表</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="detail-alert" />

    <div v-loading="loading" class="user-detail-grid">
      <div class="content-panel">
        <div class="panel-title">基础信息</div>
        <el-descriptions v-if="user" :column="1" border>
          <el-descriptions-item label="用户 ID">
            <span class="code-text">{{ user.id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="openid 摘要">
            <span class="sensitive-text">{{ summarizeOpenid(user.openid) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="手机号脱敏">
            <span class="sensitive-text">{{ user.phone ? maskPhone(user.phone) : "未绑定" }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="绑定状态">
            <el-tag :type="user.phone_bound ? 'success' : 'info'" effect="plain">
              {{ user.phone_bound ? "已绑定" : "未绑定" }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>
        <el-empty v-else description="暂无用户详情" />
      </div>

      <div class="content-panel">
        <div class="panel-title">今日额度</div>
        <div v-if="user" class="quota-grid">
          <div class="quota-item">
            <div class="metric-label">今日限制</div>
            <div class="quota-value">{{ user.quota.daily_limit }}</div>
          </div>
          <div class="quota-item">
            <div class="metric-label">已用</div>
            <div class="quota-value">{{ user.quota.used }}</div>
          </div>
          <div class="quota-item">
            <div class="metric-label">剩余</div>
            <div class="quota-value">{{ user.quota.remaining }}</div>
          </div>
        </div>
        <el-empty v-else description="暂无额度信息" />
      </div>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">最近渲染任务</div>
        <el-tag effect="plain" type="info">{{ recentRenderJobs.length }}</el-tag>
      </div>
      <el-table :data="recentRenderJobs" empty-text="暂无最近渲染任务" stripe class="data-table">
        <el-table-column label="任务 ID" min-width="150">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/supply/admin/render-jobs/${row.id}`">{{ row.id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="getJobStatusType(row.status)" effect="plain">{{ getJobStatusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="户型" min-width="150">
          <template #default="{ row }">{{ row.floor_plan_snapshot?.name ?? "未返回" }}</template>
        </el-table-column>
        <el-table-column label="风格" min-width="120">
          <template #default="{ row }">{{ row.style_template?.name ?? "未返回" }}</template>
        </el-table-column>
        <el-table-column label="完成/失败" width="100">
          <template #default="{ row }">{{ row.completed_scene_count }}/{{ row.failed_scene_count }}</template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="160">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
      </el-table>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">最近咨询线索</div>
        <el-tag effect="plain" type="info">{{ recentLeads.length }}</el-tag>
      </div>
      <el-table :data="recentLeads" empty-text="暂无最近咨询线索" stripe class="data-table">
        <el-table-column label="线索 ID" min-width="150">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/supply/admin/leads/${row.id}`">{{ row.id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="手机号脱敏" width="150">
          <template #default="{ row }">
            <span class="sensitive-text">{{ maskPhone(row.phone) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="城市" width="110">
          <template #default="{ row }">{{ row.city || "未填写" }}</template>
        </el-table-column>
        <el-table-column label="跟进状态" width="120">
          <template #default="{ row }">
            <el-tag effect="plain" type="info">{{ getLeadStatusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="关联任务" min-width="150">
          <template #default="{ row }">
            <router-link v-if="row.render_job_id" class="code-text" :to="`/supply/admin/render-jobs/${row.render_job_id}`">
              {{ row.render_job_id }}
            </router-link>
            <span v-else class="muted">无关联任务</span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";

import {
  getAdminUser,
  getErrorMessage,
  type AdminUserDetail,
  type ConsultLead,
  type RenderJobStatus,
} from "../../api/client";

const props = defineProps<{
  userId: string;
}>();

type RecentRenderJob = NonNullable<AdminUserDetail["recent_render_jobs"]>[number];
type LeadStatus = ConsultLead["status"];

const router = useRouter();
const user = ref<AdminUserDetail | null>(null);
const loading = ref(false);
const errorMessage = ref("");
const loadRequestId = ref(0);

const recentRenderJobs = computed(() => user.value?.recent_render_jobs ?? []);
const recentLeads = computed(() => user.value?.recent_leads ?? []);

function summarizeOpenid(openid: string): string {
  return openid.length > 14 ? `${openid.slice(0, 8)}...${openid.slice(-4)}` : openid;
}

function maskPhone(phone: string): string {
  return /^\d{11}$/.test(phone) ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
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

function getLeadStatusText(status: LeadStatus): string {
  const textMap: Record<LeadStatus, string> = {
    closed: "已关闭",
    contacted: "已联系",
    invalid: "无效线索",
    new: "新线索",
  };
  return textMap[status];
}

function formatDateTime(value: RecentRenderJob["created_at"]): string {
  if (!value) {
    return "未返回";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "未返回";
  }

  return date.toLocaleString("zh-CN", { hour12: false });
}

function goBack(): void {
  void router.push("/supply/admin/users");
}

async function loadUser(): Promise<void> {
  const requestId = loadRequestId.value + 1;
  const requestedUserId = props.userId;
  loadRequestId.value = requestId;
  loading.value = true;
  errorMessage.value = "";
  user.value = null;

  try {
    const nextUser = await getAdminUser(requestedUserId);
    if (requestId !== loadRequestId.value || requestedUserId !== props.userId) {
      return;
    }
    user.value = nextUser;
  } catch (error) {
    if (requestId !== loadRequestId.value || requestedUserId !== props.userId) {
      return;
    }
    errorMessage.value = getErrorMessage(error, "用户详情加载失败");
  } finally {
    if (requestId === loadRequestId.value && requestedUserId === props.userId) {
      loading.value = false;
    }
  }
}

onMounted(() => {
  void loadUser();
});

watch(
  () => props.userId,
  () => {
    void loadUser();
  },
);
</script>

<style scoped>
.detail-alert {
  margin-bottom: 14px;
}

.user-detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(320px, 0.85fr);
  gap: 16px;
}

.quota-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.quota-item {
  min-height: 86px;
  padding: 14px;
  border: 1px solid #E5E7EB;
  border-radius: 8px;
  background: #F9FAFB;
}

.quota-value {
  margin-top: 12px;
  color: #2563EB;
  font-size: 28px;
  font-weight: 700;
  line-height: 1;
}

@media (max-width: 900px) {
  .user-detail-grid {
    grid-template-columns: 1fr;
  }
}
</style>
