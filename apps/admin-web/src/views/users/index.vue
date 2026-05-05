<template>
  <section>
    <h1 class="page-title">用户列表</h1>
    <div class="page-subtitle">查看模拟微信用户、openid 摘要和手机号绑定状态。</div>

    <div class="toolbar">
      <el-input v-model="keyword" clearable placeholder="搜索用户 ID / openid / 手机号" style="max-width: 320px" />
      <el-button type="primary" :loading="loading" @click="loadUsers">刷新</el-button>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="users-alert" />

    <div class="content-panel">
      <el-table :data="filteredUsers" empty-text="暂无用户数据" stripe>
        <el-table-column label="用户 ID" min-width="220">
          <template #default="{ row }">
            <span class="code-text">{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="openid 摘要" min-width="180">
          <template #default="{ row }">{{ summarizeOpenid(row.openid) }}</template>
        </el-table-column>
        <el-table-column label="手机号" width="160">
          <template #default="{ row }">{{ row.phone ? maskPhone(row.phone) : "未绑定" }}</template>
        </el-table-column>
        <el-table-column label="绑定状态" width="120">
          <template #default="{ row }">
            <el-tag :type="row.phone ? 'success' : 'info'" effect="plain">{{ row.phone ? "已绑定" : "未绑定" }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import { getErrorMessage, listAdminUsers, type AdminUser } from "../../api/client";

const users = ref<AdminUser[]>([]);
const keyword = ref("");
const loading = ref(false);
const errorMessage = ref("");

const filteredUsers = computed(() => {
  const value = keyword.value.trim().toLowerCase();

  if (!value) {
    return users.value;
  }

  return users.value.filter((user) =>
    [user.id, user.openid, user.phone ?? ""].some((field) => field.toLowerCase().includes(value)),
  );
});

function summarizeOpenid(openid: string): string {
  return openid.length > 14 ? `${openid.slice(0, 8)}...${openid.slice(-4)}` : openid;
}

function maskPhone(phone: string): string {
  return phone.length === 11 ? `${phone.slice(0, 3)}****${phone.slice(7)}` : phone;
}

async function loadUsers(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    users.value = await listAdminUsers();
  } catch (error) {
    users.value = [];
    errorMessage.value = getErrorMessage(error, "用户列表加载失败");
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  void loadUsers();
});
</script>

<style scoped>
.users-alert {
  margin-bottom: 14px;
}
</style>
