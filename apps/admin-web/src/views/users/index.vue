<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />

    <div class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input v-model="keyword" clearable placeholder="搜索用户 ID / OpenID / 手机号" style="max-width: 320px" size="small" />
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="users" v-loading="loading" empty-text="暂无用户数据" class="data-table" style="width: 100%">
        <el-table-column label="用户 ID" width="150">
          <template #default="{ row }">
            <span class="code-text" :title="row.id">{{ (row.id || '').slice(0, 8) }}...{{ (row.id || '').slice(-4) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="OpenID" min-width="170">
          <template #default="{ row }">
            <span v-if="row.openid" class="code-text copy-target" :title="'点击复制: ' + row.openid" @click="copyText(row.openid)">
              {{ summarizeOpenid(row.openid) }}
            </span>
            <span v-else>网站用户</span>
          </template>
        </el-table-column>
        <el-table-column label="手机号" width="140">
          <template #default="{ row }">
            <span class="sensitive-text">{{ row.phone ? maskPhone(row.phone) : "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="最近活跃" width="120">
          <template #default="{ row }">{{ formatRelative(row.updated_at ?? row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="注册时间" width="110">
          <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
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
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { getErrorMessage, searchAdminUsers, type AdminUser } from "../../api/client";

const router = useRouter();
const users = ref<AdminUser[]>([]);
const keyword = ref("");
const loading = ref(false);
const errorMessage = ref("");

const currentPage = ref(1);
const pageSize = ref(20);
const total = ref(0);

function summarizeOpenid(openid: string): string {
  return openid.length > 14 ? `${openid.slice(0, 8)}...${openid.slice(-4)}` : openid;
}

function maskPhone(phone: string): string {
  if (!phone) return "—";
  return phone.length === 11 ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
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

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toISOString().slice(0, 10);
}

function goDetail(row: AdminUser) {
  router.push(`/supply/admin/users/${row.id}`);
}

async function copyText(text: string): Promise<void> {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success("已复制到剪贴板");
  } catch {
    ElMessage.error("复制失败");
  }
}

let loadVersion = 0;

async function loadUsers(): Promise<void> {
  const version = ++loadVersion;
  loading.value = true;
  errorMessage.value = "";
  try {
    const page = await searchAdminUsers({
      keyword: keyword.value.trim(),
      page: currentPage.value,
      page_size: pageSize.value,
    });
    if (version !== loadVersion) return;
    users.value = page.items;
    total.value = page.total;
  } catch (error) {
    if (version !== loadVersion) return;
    users.value = [];
    total.value = 0;
    errorMessage.value = getErrorMessage(error, "用户列表加载失败");
  } finally {
    if (version === loadVersion) loading.value = false;
  }
}

/** 条件变化后回到第一页；已在第一页时直接重新加载。 */
function reloadFromFirstPage() {
  if (currentPage.value === 1) void loadUsers();
  else currentPage.value = 1;
}

let searchTimer: ReturnType<typeof setTimeout> | undefined;
watch(keyword, () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(reloadFromFirstPage, 300);
});
watch(pageSize, reloadFromFirstPage);
watch(currentPage, () => { void loadUsers(); });

onMounted(() => { void loadUsers(); });
onBeforeUnmount(() => clearTimeout(searchTimer));
</script>

<style scoped>
.copy-target { cursor: pointer; }
.copy-target:hover { color: var(--color-primary); }
</style>
