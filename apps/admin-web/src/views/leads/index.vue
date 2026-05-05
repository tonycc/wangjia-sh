<template>
  <section>
    <h1 class="page-title">线索管理</h1>
    <div class="page-subtitle">查看小程序提交的装修咨询线索和关联渲染任务。</div>

    <div class="toolbar">
      <div class="lead-filters">
        <el-select v-model="statusFilter" clearable placeholder="线索状态" style="width: 160px">
          <el-option label="new" value="new" />
        </el-select>
        <el-select v-model="styleTemplateId" clearable placeholder="风格模板" style="width: 220px">
          <el-option v-for="style in styles" :key="style.id" :label="style.name" :value="style.id" />
        </el-select>
      </div>
      <el-button type="primary" :loading="loading" @click="loadLeads">刷新</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="leads-alert" />

    <div class="content-panel">
      <el-table :data="leads" empty-text="暂无咨询线索" stripe>
        <el-table-column label="线索 ID" min-width="220">
          <template #default="{ row }">
            <span class="code-text">{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="用户" min-width="180">
          <template #default="{ row }">
            <span class="code-text">{{ row.user_id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="手机号" width="150">
          <template #default="{ row }">{{ maskPhone(row.phone) }}</template>
        </el-table-column>
        <el-table-column prop="contact_name" label="联系人" width="120" />
        <el-table-column prop="city" label="城市" width="110" />
        <el-table-column label="渲染任务" min-width="200">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/render-jobs/${row.render_job_id}`">{{ row.render_job_id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="风格模板" min-width="160">
          <template #default="{ row }">{{ getStyleName(row.style_template_id) }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100" />
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";

import {
  getErrorMessage,
  listAdminLeads,
  listStyleTemplates,
  type ConsultLead,
  type StyleTemplate,
} from "../../api/client";

const leads = ref<ConsultLead[]>([]);
const styles = ref<StyleTemplate[]>([]);
const loading = ref(false);
const errorMessage = ref("");
const statusFilter = ref("");
const styleTemplateId = ref("");

function maskPhone(phone: string): string {
  return phone.length === 11 ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
}

function getStyleName(templateId: string): string {
  return styles.value.find((style) => style.id === templateId)?.name ?? templateId;
}

async function loadStyles(): Promise<void> {
  try {
    styles.value = await listStyleTemplates();
  } catch {
    styles.value = [];
  }
}

async function loadLeads(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    leads.value = await listAdminLeads({
      status: statusFilter.value || undefined,
      style_template_id: styleTemplateId.value || undefined,
    });
  } catch (error) {
    leads.value = [];
    errorMessage.value = getErrorMessage(error, "线索列表加载失败");
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  void loadStyles();
  void loadLeads();
});
</script>

<style scoped>
.lead-filters {
  display: flex;
  gap: 12px;
}

.leads-alert {
  margin-bottom: 14px;
}
</style>
