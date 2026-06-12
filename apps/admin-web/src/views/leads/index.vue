<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">线索管理</h1>
        <div class="page-subtitle">小程序咨询线索、手机号脱敏和跟进状态管理。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadLeads">刷新线索</el-button>
    </div>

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
      <div class="filter-row">
        <el-input v-model="search" placeholder="搜索手机号" clearable style="width: 240px" size="small" />
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div class="content-panel">
      <el-table :data="filteredLeads" empty-text="暂无咨询线索" class="data-table">
        <el-table-column label="手机号" width="130">
          <template #default="{ row }">
            <span class="sensitive-text">{{ maskPhone(row.phone) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <span class="status-tag" :class="getLeadStatusClass(row.status)">{{ getLeadStatusText(row.status) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="联系人" min-width="100">
          <template #default="{ row }">{{ row.contact_name || "—" }}</template>
        </el-table-column>
        <el-table-column label="风格偏好" min-width="120">
          <template #default="{ row }">{{ getStyleName(row.style_template_id) }}</template>
        </el-table-column>
        <el-table-column label="城市" width="100">
          <template #default="{ row }">{{ row.city || "—" }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="120">
          <template #default="{ row }">{{ formatRelative(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <router-link :to="`/supply/admin/leads/${row.id}`" class="table-action">详情</router-link>
          </template>
        </el-table-column>
      </el-table>

      <div class="table-footer">
        <span class="footer-total">共 {{ filteredLeads.length }} 条</span>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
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
const search = ref("");

const statusTabs = [
  { key: "", label: "全部" },
  { key: "new", label: "新线索" },
  { key: "contacted", label: "待跟进" },
  { key: "closed", label: "已关闭" },
  { key: "invalid", label: "无效" },
];

const filteredLeads = computed(() => {
  return leads.value.filter((lead: ConsultLead) => {
    const matchStatus = !statusFilter.value || lead.status === statusFilter.value;
    const s = search.value.trim().toLowerCase();
    const matchSearch = !s || lead.phone.toLowerCase().includes(s);
    return matchStatus && matchSearch;
  });
});

function getStatusCount(statusKey: string): number {
  if (!statusKey) return leads.value.length;
  return leads.value.filter((l: ConsultLead) => l.status === statusKey).length;
}

function getLeadStatusText(status: string): string {
  const map: Record<string, string> = {
    new: "新线索", contacted: "待跟进", closed: "已关闭", invalid: "无效",
  };
  return map[status] ?? status;
}

function getLeadStatusClass(status: string): string {
  if (status === "new") return "new";
  if (status === "contacted") return "processing";
  if (status === "invalid") return "failed";
  if (status === "closed") return "closed";
  return "pending";
}

function maskPhone(phone: string): string {
  if (!phone) return "—";
  return phone.length === 11 ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
}

function getStyleName(templateId: string): string {
  return styles.value.find((s: StyleTemplate) => s.id === templateId)?.name ?? "—";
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

async function loadStyles(): Promise<void> {
  try { styles.value = await listStyleTemplates(); } catch { styles.value = []; }
}

async function loadLeads(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  try { leads.value = await listAdminLeads(); } catch (error) {
    leads.value = [];
    errorMessage.value = getErrorMessage(error, "线索列表加载失败");
  } finally { loading.value = false; }
}

onMounted(() => {
  void loadStyles();
  void loadLeads();
});
</script>

<style scoped>
.filter-panel { display: flex; flex-direction: column; gap: 14px; }

.status-tabs {
  display: flex;
  gap: 0;
  border-bottom: 1px solid var(--color-border);
}
.status-tab {
  padding: 8px 16px;
  border: none;
  background: none;
  font-size: 13px;
  color: #6B7280;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: color 0.15s, border-color 0.15s;
}
.status-tab:hover { color: #374151; }
.status-tab.active { color: #111827; border-bottom-color: #111827; }
.tab-count {
  font-size: 11px;
  background: #F3F4F6;
  padding: 1px 6px;
  border-radius: 10px;
  color: #6B7280;
}
.status-tab.active .tab-count { background: #111827; color: #fff; }

.filter-row { display: flex; align-items: center; gap: 12px; }

.table-action { color: #2563EB; font-size: 12px; cursor: pointer; }
.table-action:hover { text-decoration: underline; }

.table-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-top: 14px;
  border-top: 1px solid #F3F4F6;
  margin-top: 4px;
}
.footer-total { font-size: 12px; color: #9CA3AF; }
</style>
