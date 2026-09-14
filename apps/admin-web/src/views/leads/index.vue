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
        <el-input v-model="search" placeholder="搜索手机号" clearable style="width: 240px" size="small" />
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="pagedLeads" v-loading="loading" empty-text="暂无咨询线索" class="data-table" style="width: 100%">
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
            <el-button link type="primary" size="small" @click="goDetail(row)">详情</el-button>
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
  listAdminLeads,
  listStyleTemplateOptions,
  type ConsultLead,
  type StyleTemplateOption,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";

const router = useRouter();
const leads = ref<ConsultLead[]>([]);
const styles = ref<StyleTemplateOption[]>([]);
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
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedLeads,
} = useLocalPagination(filteredLeads, [statusFilter, search]);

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

function getStyleName(templateId: string | null): string {
  return styles.value.find((s: StyleTemplateOption) => s.id === templateId)?.name ?? "—";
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

function goDetail(row: ConsultLead) {
  router.push(`/supply/admin/leads/${row.id}`);
}

async function loadStyles(): Promise<void> {
  try { styles.value = await listStyleTemplateOptions(); } catch { styles.value = []; }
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
</style>
