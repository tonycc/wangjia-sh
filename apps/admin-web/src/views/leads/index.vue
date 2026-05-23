<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">线索跟进</h1>
        <div class="page-subtitle">查看小程序提交的装修咨询线索、手机号脱敏结果和关联任务。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadLeads">刷新线索</el-button>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">筛选条件</div>
        <div class="status-note">手机号脱敏展示；进入详情页可更新跟进状态和备注。</div>
      </div>
      <div class="filter-bar">
        <el-select v-model="statusFilter" clearable placeholder="跟进状态" style="width: 160px">
          <el-option label="new" value="new" />
          <el-option label="contacted" value="contacted" />
          <el-option label="invalid" value="invalid" />
          <el-option label="closed" value="closed" />
        </el-select>
        <el-select v-model="styleTemplateId" clearable placeholder="风格模板" style="width: 220px">
          <el-option v-for="style in styles" :key="style.id" :label="style.name" :value="style.id" />
        </el-select>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="leads-alert" />

    <div class="content-panel">
      <el-table :data="leads" empty-text="暂无咨询线索" stripe class="data-table">
        <el-table-column label="线索 ID" min-width="220">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/leads/${row.id}`">{{ row.id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="用户" min-width="180">
          <template #default="{ row }">
            <span class="sensitive-text">{{ row.user_id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="手机号脱敏" width="150">
          <template #default="{ row }">
            <span class="sensitive-text">{{ maskPhone(row.phone) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="contact_name" label="联系人" width="120" />
        <el-table-column prop="city" label="城市" width="110" />
        <el-table-column label="关联任务" min-width="200">
          <template #default="{ row }">
            <router-link class="code-text" :to="`/render-jobs/${row.render_job_id}`">{{ row.render_job_id }}</router-link>
          </template>
        </el-table-column>
        <el-table-column label="风格模板" min-width="160">
          <template #default="{ row }">{{ getStyleName(row.style_template_id) }}</template>
        </el-table-column>
        <el-table-column label="跟进状态" width="120">
          <template #default="{ row }">
            <el-tag effect="plain" type="info">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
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
.leads-alert {
  margin-bottom: 14px;
}
</style>
