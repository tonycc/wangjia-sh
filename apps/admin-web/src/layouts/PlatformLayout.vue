<script setup lang="ts">
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";
import { useAuthStore } from "../stores/auth";
import { useIdentityStore } from "../stores/identity";

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const identity = useIdentityStore();

const username = computed(
  () => identity.me?.display_name || identity.me?.email || identity.me?.phone || "平台管理员",
);

async function logout() {
  await auth.logout();
  router.replace("/platform/login");
}
</script>

<template>
  <div class="platform-layout">
    <header class="platform-bar">
      <router-link to="/platform" class="platform-brand">
        <span class="platform-logo">WJ</span>
        <span class="platform-name">平台管理后台</span>
      </router-link>
      <nav class="platform-nav" aria-label="平台管理导航">
        <router-link
          to="/platform"
          class="platform-nav-item"
          :class="{ active: route.path === '/platform' }"
        >
          平台概览
        </router-link>
        <router-link
          v-if="identity.hasPermission('platform:user:manage')"
          to="/platform/permissions"
          class="platform-nav-item"
          :class="{ active: route.path === '/platform/permissions' }"
        >
          权限目录
        </router-link>
        <router-link
          v-if="identity.hasPermission('platform:style:manage')"
          to="/platform/style-templates"
          class="platform-nav-item"
          :class="{ active: route.path === '/platform/style-templates' }"
        >
          设计风格
        </router-link>
      </nav>
      <div class="platform-user">
        <span class="platform-username">{{ username }}</span>
        <el-button text size="small" @click="logout">退出登录</el-button>
      </div>
    </header>

    <main class="platform-content">
      <router-view />
    </main>
  </div>
</template>

<style scoped>
.platform-layout {
  min-height: 100vh;
  background: var(--color-bg-page);
}
.platform-bar {
  display: grid;
  grid-template-columns: minmax(220px, 1fr) auto minmax(220px, 1fr);
  align-items: center;
  height: 56px;
  padding: 0 24px;
  border-bottom: 1px solid var(--color-border);
  background: var(--color-bg-base);
}
.platform-brand,
.platform-user,
.platform-nav {
  display: flex;
  align-items: center;
}
.platform-brand,
.platform-user {
  gap: 10px;
}
.platform-logo {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: var(--radius-button);
  background: var(--color-text-heading);
  color: var(--color-bg-base);
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-heading);
}
.platform-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-heading);
}
.platform-nav {
  align-self: stretch;
  gap: 24px;
}
.platform-nav-item {
  display: inline-flex;
  align-items: center;
  height: 100%;
  border-bottom: 2px solid transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
}
.platform-nav-item:hover,
.platform-nav-item.active {
  color: var(--color-text-heading);
}
.platform-nav-item.active {
  border-bottom-color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}
.platform-user {
  justify-self: end;
}
.platform-username {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}
.platform-content {
  max-width: 1280px;
  margin: 0 auto;
  padding: 28px 24px 48px;
}
</style>
