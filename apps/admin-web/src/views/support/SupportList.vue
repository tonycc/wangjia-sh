<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import SupportReplyDialog from "../../components/support/SupportReplyDialog.vue";
import {
  getAdminSupportTicket,
  getErrorMessage,
  listAdminSupportTickets,
  replyAdminSupportTicket,
  type SupportTicketDetail,
  type SupportTicketSummary,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";
import { formatSupportTime, roleLabel, supportStatusClass, supportStatusLabel } from "./labels";

const router = useRouter();
const tickets = ref<SupportTicketSummary[]>([]);
const loading = ref(false);
const error = ref("");
const statusFilter = ref("");
const roleFilter = ref("");
const replyVisible = ref(false);
const replyTicket = ref<SupportTicketDetail | null>(null);
const replySending = ref(false);
const replyError = ref("");

const statusTabs = [
  { key: "", label: "全部" },
  { key: "pending", label: "待回复" },
  { key: "replied", label: "已回复" },
  { key: "closed", label: "已关闭" },
];

const roleOptions = computed(() => {
  const names = new Map<string, string>();
  for (const ticket of tickets.value) {
    for (const role of ticket.roles) {
      if (!names.has(role.code)) names.set(role.code, role.name);
    }
  }
  return [...names.entries()].map(([value, label]) => ({ value, label }));
});

const filtered = computed(() =>
  tickets.value.filter((ticket) => {
    const matchesStatus = !statusFilter.value || ticket.status === statusFilter.value;
    const matchesRole = !roleFilter.value || ticket.roles.some((role) => role.code === roleFilter.value);
    return matchesStatus && matchesRole;
  }),
);

const { currentPage, pageSize, total, pagedItems } = useLocalPagination(filtered, [statusFilter, roleFilter]);

function statusCount(key: string): number {
  if (!key) return tickets.value.length;
  return tickets.value.filter((ticket) => ticket.status === key).length;
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    tickets.value = await listAdminSupportTickets();
  } catch (err) {
    tickets.value = [];
    error.value = getErrorMessage(err, "客服工单加载失败");
  } finally {
    loading.value = false;
  }
}

function goDetail(row: SupportTicketSummary) {
  router.push(`/supply/admin/support/${row.id}`);
}

async function openReply(row: SupportTicketSummary) {
  replyError.value = "";
  try {
    replyTicket.value = await getAdminSupportTicket(row.id);
    replyVisible.value = true;
  } catch (err) {
    error.value = getErrorMessage(err, "工单加载失败");
  }
}

async function submitReply(body: string) {
  if (!replyTicket.value) return;
  replySending.value = true;
  replyError.value = "";
  try {
    await replyAdminSupportTicket(replyTicket.value.id, body);
    replyVisible.value = false;
    ElMessage.success("已回复");
    await load();
  } catch (err) {
    replyError.value = getErrorMessage(err, "回复失败");
  } finally {
    replySending.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="ops-page">
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />

    <section class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in statusTabs"
          :key="tab.key"
          type="button"
          class="status-tab"
          :class="{ active: statusFilter === tab.key }"
          @click="statusFilter = tab.key"
        >
          {{ tab.label }}
          <span class="tab-count">{{ statusCount(tab.key) }}</span>
        </button>
      </div>
      <div class="filter-bar">
        <el-select v-model="roleFilter" placeholder="全部角色" clearable style="width: 180px">
          <el-option
            v-for="option in roleOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
      </div>
    </section>

    <section class="content-panel">
      <el-table
        :data="pagedItems"
        v-loading="loading"
        class="data-table"
        empty-text="暂无客服工单"
        style="width: 100%"
      >
        <el-table-column label="编号" width="120">
          <template #default="{ row }">
            <span class="code-text">{{ row.id.slice(0, 8) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="角色" min-width="120">
          <template #default="{ row }">{{ roleLabel(row.roles) }}</template>
        </el-table-column>
        <el-table-column label="提交人" width="120">
          <template #default="{ row }">{{ row.submitter_display_name }}</template>
        </el-table-column>
        <el-table-column label="问题" min-width="200">
          <template #default="{ row }">{{ row.subject }}</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <span class="status-tag" :class="supportStatusClass(row.status)">
              {{ supportStatusLabel(row.status) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="更新" width="150">
          <template #default="{ row }">{{ formatSupportTime(row.updated_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status !== 'closed'"
              link
              type="primary"
              size="small"
              @click="openReply(row)"
            >
              回复
            </el-button>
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
    </section>

    <SupportReplyDialog
      v-if="replyVisible"
      v-model="replyVisible"
      :ticket="replyTicket"
      :sending="replySending"
      :error="replyError"
      @submit="submitReply"
    />
  </div>
</template>
