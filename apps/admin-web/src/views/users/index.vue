<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">用户运营</h1>
        <div class="page-subtitle">查看模拟微信用户、openid 摘要、手机号脱敏和剩余额度接入状态。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadUsers">刷新用户</el-button>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">筛选条件</div>
        <div class="status-note">当前管理端用户 API 未返回剩余额度，列表仅展示接入占位。</div>
      </div>
      <div class="filter-bar">
        <el-input v-model="keyword" clearable placeholder="搜索用户 ID / openid / 手机号" style="max-width: 320px" />
        <el-tag effect="plain" type="info">openid 摘要</el-tag>
        <el-tag effect="plain" type="success">手机号脱敏</el-tag>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" class="users-alert" />

    <div class="content-panel">
      <el-table :data="filteredUsers" empty-text="暂无用户数据" stripe class="data-table">
        <el-table-column label="用户 ID" min-width="220">
          <template #default="{ row }">
            <span class="code-text">{{ row.id }}</span>
          </template>
        </el-table-column>
        <el-table-column label="openid 摘要" min-width="180">
          <template #default="{ row }">
            <span class="sensitive-text">{{ summarizeOpenid(row.openid) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="手机号脱敏" width="160">
          <template #default="{ row }">
            <span class="sensitive-text">{{ row.phone ? maskPhone(row.phone) : "未绑定" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="绑定状态" width="120">
          <template #default="{ row }">
            <el-tag :type="row.phone ? 'success' : 'info'" effect="plain">{{ row.phone ? "已绑定" : "未绑定" }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="剩余额度" width="150">
          <template #default>
            <el-tag effect="plain" type="warning">MVP 未接入</el-tag>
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
