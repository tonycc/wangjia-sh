<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">用户管理</h1>
        <div class="page-subtitle">微信用户、openid 摘要、手机号脱敏和详情入口。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadUsers">刷新用户</el-button>
    </div>

    <div class="content-panel filter-panel">
      <el-input v-model="keyword" clearable placeholder="搜索用户 ID / OpenID / 手机号" style="max-width: 320px" size="small" />
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div class="content-panel">
      <el-table :data="filteredUsers" empty-text="暂无用户数据" class="data-table">
        <el-table-column label="用户 ID" width="150">
          <template #default="{ row }">
            <span class="code-text" :title="row.id">{{ (row.id || '').slice(0, 8) }}...{{ (row.id || '').slice(-4) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="OpenID" width="170">
          <template #default="{ row }">
            <span class="code-text copy-target" :title="'点击复制: ' + row.openid" @click="copyText(row.openid)">
              {{ summarizeOpenid(row.openid) }}
            </span>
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
            <router-link :to="`/supply/admin/users/${row.id}`" class="table-action">详情</router-link>
          </template>
        </el-table-column>
      </el-table>

      <div class="table-footer">
        <span class="footer-total">共 {{ filteredUsers.length }} 条</span>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { getErrorMessage, listAdminUsers, type AdminUser } from "../../api/client";

const users = ref<AdminUser[]>([]);
const keyword = ref("");
const loading = ref(false);
const errorMessage = ref("");

const filteredUsers = computed(() => {
  const val = keyword.value.trim().toLowerCase();
  if (!val) return users.value;
  return users.value.filter((u: AdminUser) =>
    [u.id, u.openid, u.phone ?? ""].some((f) => f.toLowerCase().includes(val)),
  );
});

function summarizeOpenid(openid: string): string {
  if (!openid) return "—";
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

async function copyText(text: string): Promise<void> {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success("已复制到剪贴板");
  } catch {
    ElMessage.error("复制失败");
  }
}

async function loadUsers(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  try { users.value = await listAdminUsers(); } catch (error) {
    users.value = [];
    errorMessage.value = getErrorMessage(error, "用户列表加载失败");
  } finally { loading.value = false; }
}

onMounted(() => { void loadUsers(); });
</script>

<style scoped>
.filter-panel { margin-bottom: 0; }

.copy-target { cursor: pointer; }
.copy-target:hover { color: #2563EB; }

.table-action { color: #2563EB; font-size: 12px; }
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
