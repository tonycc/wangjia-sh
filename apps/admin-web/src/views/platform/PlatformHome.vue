<script setup lang="ts">
import { useRouter } from "vue-router";
import { useAuthStore } from "../../stores/auth";
import { useIdentityStore } from "../../stores/identity";

const router = useRouter();
const auth = useAuthStore();
const identity = useIdentityStore();

// Platform capabilities are the platform:* line — the dedicated console
// (tenant management, module access, cross-tenant membership) lands separately.
const upcoming = [
  { title: "租户管理", desc: "创建 / 停用租户、维护租户基础信息" },
  { title: "模块授权", desc: "配置各租户可用的业务模块" },
  { title: "成员与角色", desc: "跨租户管理 membership 与角色绑定" },
];

async function logout() {
  await auth.logout();
  router.replace("/platform/login");
}
</script>

<template>
  <div class="platform-page">
    <header class="platform-bar">
      <div class="platform-brand">
        <span class="platform-logo">WJ</span>
        <span class="platform-name">平台管理后台</span>
      </div>
      <div class="platform-user">
        <span class="platform-username">
          {{ identity.me?.display_name || identity.me?.username || "平台管理员" }}
        </span>
        <el-button text size="small" @click="logout">退出登录</el-button>
      </div>
    </header>

    <main class="platform-body">
      <h2 class="page-title">平台管理后台</h2>
      <p class="page-subtitle">
        欢迎，{{ identity.me?.display_name || identity.me?.username || "平台管理员" }}
      </p>

      <div class="metric-grid">
        <div class="metric-card">
          <div class="metric-label">当前身份</div>
          <div class="metric-value">平台管理员</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">平台角色</div>
          <div class="metric-value">{{ identity.roles.join("、") || "-" }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">平台权限点数</div>
          <div class="metric-value">{{ identity.permissions.length }}</div>
        </div>
      </div>

      <section class="platform-section">
        <h3 class="section-title">平台功能</h3>
        <el-alert
          title="平台控制台建设中"
          type="info"
          description="以下平台级功能将在后续版本开放。"
          show-icon
          :closable="false"
          class="section-note"
        />
        <div class="feature-grid">
          <div v-for="item in upcoming" :key="item.title" class="feature-card">
            <div class="feature-head">
              <span class="feature-title">{{ item.title }}</span>
              <span class="feature-tag">即将开放</span>
            </div>
            <p class="feature-desc">{{ item.desc }}</p>
          </div>
        </div>
      </section>
    </main>
  </div>
</template>

<style scoped>
.platform-page {
  min-height: 100vh;
  background: #f9fafb;
}
.platform-bar {
  height: 56px;
  padding: 0 24px;
  background: #fff;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.platform-brand {
  display: flex;
  align-items: center;
  gap: 10px;
}
.platform-logo {
  width: 32px;
  height: 32px;
  background: #111827;
  color: #fff;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 700;
}
.platform-name {
  font-size: 15px;
  font-weight: 700;
  color: #111827;
}
.platform-user {
  display: flex;
  align-items: center;
  gap: 12px;
}
.platform-username {
  font-size: 13px;
  color: #4b5563;
}
.platform-body {
  max-width: 960px;
  margin: 0 auto;
  padding: 32px 24px;
}
.page-title {
  font-size: 20px;
  font-weight: 700;
  color: #111827;
  margin: 0 0 4px;
}
.page-subtitle {
  font-size: 13px;
  color: #9ca3af;
  margin: 0 0 24px;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
  margin-bottom: 32px;
}
.metric-card {
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 16px 18px;
}
.metric-label {
  font-size: 12px;
  color: #9ca3af;
  margin-bottom: 6px;
}
.metric-value {
  font-size: 18px;
  font-weight: 700;
  color: #111827;
}
.section-title {
  font-size: 15px;
  font-weight: 700;
  color: #111827;
  margin: 0 0 12px;
}
.section-note {
  margin-bottom: 16px;
}
.feature-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.feature-card {
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 16px 18px;
}
.feature-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.feature-title {
  font-size: 14px;
  font-weight: 600;
  color: #111827;
}
.feature-tag {
  font-size: 11px;
  color: #9ca3af;
  border: 1px solid #e5e7eb;
  border-radius: 999px;
  padding: 1px 8px;
}
.feature-desc {
  font-size: 12px;
  color: #6b7280;
  margin: 0;
  line-height: 1.5;
}
</style>
