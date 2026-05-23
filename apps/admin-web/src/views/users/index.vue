<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">用户运营</h1>
        <div class="page-subtitle">查看模拟微信用户、openid 摘要、手机号脱敏和详情入口。</div>
      </div>
      <el-button type="primary" :loading="loading" @click="loadUsers">刷新用户</el-button>
    </div>

    <div class="content-panel">
      <div class="panel-heading">
        <div class="panel-title">筛选条件</div>
        <div class="status-note">今日额度、最近渲染任务和最近咨询线索请进入详情查看。</div>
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
            <router-link class="code-text" :to="`/users/${row.id}`">{{ row.id }}</router-link>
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
            <el-tag effect="plain" type="info">详情页查看</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row.id)">查看详情</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import { getErrorMessage, listAdminUsers, type AdminUser } from "../../api/client";

const router = useRouter();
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

function openDetail(userId: string): void {
  void router.push(`/users/${userId}`);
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
