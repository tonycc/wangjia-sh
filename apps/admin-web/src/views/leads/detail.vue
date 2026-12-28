<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="detail-alert" />

    <div v-loading="loading" class="lead-detail-grid">
      <div class="content-panel">
        <div class="panel-toolbar">
          <div class="panel-title">基础信息</div>
        </div>
        <el-descriptions v-if="lead" :column="1" border>
          <el-descriptions-item label="线索 ID">
            <span class="code-text">{{ lead.id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="用户 ID">
            <span class="sensitive-text">{{ lead.user_id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="手机号脱敏">
            <span class="sensitive-text">{{ maskPhone(lead.phone) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="联系人">{{ lead.contact_name || "未填写" }}</el-descriptions-item>
          <el-descriptions-item label="城市">{{ lead.city || "未填写" }}</el-descriptions-item>
          <el-descriptions-item label="当前状态">
            <el-tag effect="plain" type="info">{{ getStatusLabel(lead.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="备注">{{ lead.note || "无" }}</el-descriptions-item>
          <el-descriptions-item label="关联渲染任务">
            <router-link v-if="lead.render_job_id" class="code-text" :to="`/supply/admin/render-jobs/${lead.render_job_id}`">
              {{ lead.render_job_id }}
            </router-link>
            <span v-else class="muted">无关联任务</span>
          </el-descriptions-item>
          <el-descriptions-item v-if="lead.render_image_url" label="关联效果图">
            <el-image
              :src="lead.render_image_url"
              :preview-src-list="[lead.render_image_url]"
              fit="cover"
              style="width: 240px; aspect-ratio: 4 / 3; border-radius: 8px"
            />
          </el-descriptions-item>
          <el-descriptions-item v-if="lead.user_plan_id" label="用户方案 ID">
            <span class="code-text">{{ lead.user_plan_id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="设计风格 ID">
            <span v-if="lead.style_template_id" class="code-text">{{ lead.style_template_id }}</span>
            <span v-else class="muted">无关联风格</span>
          </el-descriptions-item>
          <el-descriptions-item label="户型快照 ID">
            <span v-if="lead.plan_snapshot_id" class="code-text">{{ lead.plan_snapshot_id }}</span>
            <span v-else class="muted">无关联户型</span>
          </el-descriptions-item>
        </el-descriptions>
        <el-empty v-else description="暂无线索详情" />
      </div>

      <div class="content-panel">
        <div class="panel-title">跟进处理</div>
        <el-form label-position="top">
          <el-form-item label="跟进状态">
            <el-select v-model="formStatus" placeholder="跟进状态" :disabled="!lead" class="followup-control">
              <el-option
                v-for="option in statusOptions"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="跟进备注">
            <el-input
              v-model="followUpNote"
              type="textarea"
              :autosize="{ minRows: 5, maxRows: 8 }"
              maxlength="1000"
              show-word-limit
              :disabled="!lead"
            />
          </el-form-item>
          <el-button type="primary" :loading="saving" :disabled="!lead || !canSaveFollowUp" @click="saveFollowUp">
            保存跟进
          </el-button>
        </el-form>
      </div>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">跟进记录</div>
        <el-tag effect="plain" type="info">{{ followups.length }}</el-tag>
      </div>
      <el-table :data="followups" empty-text="暂无跟进记录" stripe class="data-table">
        <el-table-column label="创建时间" width="190">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作人" width="140">
          <template #default="{ row }">{{ row.operator_id }}</template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag effect="plain" type="info">{{ getStatusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="备注" min-width="260">
          <template #default="{ row }">{{ row.note || "无" }}</template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";

import {
  getAdminLead,
  getErrorMessage,
  updateAdminLead,
  type ConsultLeadDetail,
} from "../../api/client";

type LeadStatus = ConsultLeadDetail["status"];

const route = useRoute();
const leadId = route.params.id as string;
const lead = ref<ConsultLeadDetail | null>(null);
const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const formStatus = ref<LeadStatus>("new");
const followUpNote = ref("");
const loadRequestId = ref(0);

const statusOptions: Array<{ label: string; value: LeadStatus }> = [
  { label: "新线索", value: "new" },
  { label: "已联系", value: "contacted" },
  { label: "无效线索", value: "invalid" },
  { label: "已关闭", value: "closed" },
];

const followups = computed(() => lead.value?.followups ?? []);
const canSaveFollowUp = computed(() => {
  if (!lead.value) {
    return false;
  }

  return formStatus.value !== lead.value.status || followUpNote.value.trim().length > 0;
});

function getStatusLabel(status: LeadStatus): string {
  return statusOptions.find((option) => option.value === status)?.label ?? status;
}

function maskPhone(phone: string): string {
  return /^\d{11}$/.test(phone) ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
}

function formatDateTime(value: string): string {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return date.toLocaleString("zh-CN", {
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

function syncForm(nextLead: ConsultLeadDetail): void {
  lead.value = nextLead;
  formStatus.value = nextLead.status;
}

function resetDraft(): void {
  lead.value = null;
  formStatus.value = "new";
  followUpNote.value = "";
}

async function loadLead(): Promise<void> {
  const requestId = loadRequestId.value + 1;
  const requestedLeadId = leadId;
  loadRequestId.value = requestId;
  loading.value = true;
  errorMessage.value = "";
  resetDraft();

  try {
    const nextLead = await getAdminLead(requestedLeadId);
    if (requestId !== loadRequestId.value || requestedLeadId !== leadId) {
      return;
    }
    syncForm(nextLead);
  } catch (error) {
    if (requestId !== loadRequestId.value || requestedLeadId !== leadId) {
      return;
    }
    lead.value = null;
    errorMessage.value = getErrorMessage(error, "线索详情加载失败");
  } finally {
    if (requestId === loadRequestId.value && requestedLeadId === leadId) {
      loading.value = false;
    }
  }
}

async function saveFollowUp(): Promise<void> {
  if (!lead.value) {
    return;
  }

  saving.value = true;
  errorMessage.value = "";

  try {
    const currentLeadId = leadId;
    const note = followUpNote.value.trim();
    const updatedLead = await updateAdminLead(currentLeadId, {
      follow_up_note: note || null,
      status: formStatus.value,
    });
    if (currentLeadId !== leadId) {
      return;
    }
    syncForm(updatedLead);
    followUpNote.value = "";
    ElMessage.success("保存成功");
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "保存跟进失败");
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void loadLead();
});

watch(
  () => leadId,
  () => {
    void loadLead();
  },
);
</script>

<style scoped>
.detail-alert {
  margin-bottom: 14px;
}

.lead-detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(320px, 0.9fr);
  gap: 16px;
}

.followup-control {
  width: 220px;
}

@media (max-width: 900px) {
  .lead-detail-grid {
    grid-template-columns: 1fr;
  }
}
</style>
