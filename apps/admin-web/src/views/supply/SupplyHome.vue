<script setup lang="ts">
import { useIdentityStore } from "../../stores/identity";

const identity = useIdentityStore();
</script>

<template>
  <div class="supply-home">
    <h2 class="page-title">供应链工作台</h2>
    <p class="page-subtitle">欢迎，{{ identity.me?.display_name || identity.me?.username || "用户" }}</p>
    <div v-if="identity.permissions.length === 0" class="empty-permission">
      <el-alert
        title="暂无权限"
        type="info"
        description="请联系本租户管理员授予权限后，再访问业务功能。"
        show-icon
        :closable="false"
      />
    </div>
    <div v-else class="metric-grid">
      <div class="metric-card">
        <div class="metric-label">当前租户</div>
        <div class="metric-value">{{ identity.tenant?.name || "-" }}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">角色数</div>
        <div class="metric-value">{{ identity.roles.length }}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">权限点数</div>
        <div class="metric-value">{{ identity.permissions.length }}</div>
      </div>
      <div class="metric-card">
        <div class="metric-label">已启用模块</div>
        <div class="metric-value">{{ identity.modulesEnabled.length }}</div>
      </div>
    </div>
  </div>
</template>
