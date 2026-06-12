<script setup lang="ts">
import { computed, ref } from "vue";
import { useRouter, useRoute } from "vue-router";
import { useAuthStore } from "../stores/auth";
import { useIdentityStore } from "../stores/identity";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();
const identity = useIdentityStore();

interface MenuGroup {
  label: string;
  items: MenuItem[];
  collapsed: boolean;
}

interface MenuItem {
  path: string;
  label: string;
  icon?: string;
  permission?: string;
}

const menuGroups = ref<MenuGroup[]>([
  {
    label: "运营管理",
    collapsed: false,
    items: [
      { path: "/supply/admin", label: "运营概览", icon: "📊", permission: "admin:read" },
      { path: "/supply/admin/render-jobs", label: "渲染任务", icon: "🖼", permission: "admin:read" },
      { path: "/supply/admin/leads", label: "线索管理", icon: "📋", permission: "admin:leads:write" },
      { path: "/supply/admin/users", label: "用户管理", icon: "👥", permission: "admin:read" },
    ],
  },
  {
    label: "模板 & 配置",
    collapsed: false,
    items: [
      { path: "/supply/admin/style-templates", label: "风格模板", icon: "🎨", permission: "admin:config:write" },
      { path: "/supply/admin/config", label: "运营配置", icon: "⚙️", permission: "admin:config:write" },
    ],
  },
  {
    label: "供应链",
    collapsed: false,
    items: [
      { path: "/supply", label: "工作台", icon: "🏠" },
      { path: "/supply/materials/list", label: "材料库", icon: "📦", permission: "material:read" },
      { path: "/supply/materials/categories", label: "类目管理", icon: "📂", permission: "material:write" },
      { path: "/supply/materials/brands", label: "品牌管理", icon: "🏷", permission: "material:write" },
      { path: "/supply/materials/products", label: "产品管理", icon: "🧱", permission: "material:write" },
      { path: "/supply/materials/skus", label: "SKU 管理", icon: "📐", permission: "material:write" },
      { path: "/supply/materials/price-lists", label: "价格表", icon: "💰", permission: "material:price:write" },
      { path: "/supply/roles", label: "角色管理", icon: "🔑", permission: "tenant:role:manage" },
      { path: "/supply/members", label: "成员授权", icon: "👤", permission: "tenant:member:manage" },
      { path: "/supply/members/sessions", label: "成员会话", icon: "🔗", permission: "tenant:member:manage" },
      { path: "/supply/quote/list", label: "报价管理", icon: "💵", permission: "quote:read" },
      { path: "/supply/sessions", label: "我的会话", icon: "📄" },
    ],
  },
]);

function toggleGroup(index: number) {
  menuGroups.value[index].collapsed = !menuGroups.value[index].collapsed;
}

function hasVisibleItems(group: MenuGroup): boolean {
  return group.items.some(
    (item) => !item.permission || identity.hasPermission(item.permission),
  );
}

const activePath = computed(() => {
  const p = route.path;
  // Match admin/config sub-routes to /supply/admin/config
  if (p.startsWith("/supply/admin/config")) return "/supply/admin/config";
  for (const group of menuGroups.value) {
    for (const item of group.items) {
      if (item.path !== "/supply" && p.startsWith(item.path)) return item.path;
    }
  }
  return p === "/supply" ? p : "/supply";
});

async function handleLogout() {
  await auth.logout();
  router.replace("/login");
}

const username = computed(
  () => identity.me?.display_name || identity.me?.username || "用户",
);

const userInitial = computed(() => username.value.charAt(0).toUpperCase());
</script>

<template>
  <el-container class="supply-layout">
    <el-aside class="supply-sidebar" width="240px">
      <div class="sidebar-brand">
        <div class="brand-logo">WJ</div>
        <span class="brand-name">WANGJIA AI</span>
      </div>

      <div class="sidebar-nav">
        <template v-for="(group, gi) in menuGroups" :key="group.label">
          <div v-if="hasVisibleItems(group)" class="nav-group">
            <button class="nav-group-label" @click="toggleGroup(gi)" :aria-expanded="!group.collapsed">
              <span>{{ group.label }}</span>
              <svg
                class="nav-group-chevron"
                :class="{ rotated: !group.collapsed }"
                width="12" height="12" viewBox="0 0 12 12"
              >
                <path d="M4 2L8 6L4 10" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round"/>
              </svg>
            </button>
            <template v-if="!group.collapsed">
              <template v-for="item in group.items" :key="item.path">
                <router-link
                  v-if="!item.permission || identity.hasPermission(item.permission)"
                  :to="item.path"
                  class="nav-item"
                  :class="{ active: activePath === item.path }"
                >
                  <span v-if="item.icon" class="nav-icon">{{ item.icon }}</span>
                  {{ item.label }}
                </router-link>
              </template>
            </template>
          </div>
        </template>
      </div>

      <div class="sidebar-footer">
        <div class="sidebar-user">
          <div class="user-avatar">{{ userInitial }}</div>
          <div class="user-info">
            <span class="user-name">{{ username }}</span>
            <span class="user-tenant">{{ identity.tenant?.name }}</span>
          </div>
        </div>
        <button class="logout-btn" @click="handleLogout">退出登录</button>
      </div>
    </el-aside>

    <el-container>
      <el-header class="supply-header" height="56px">
        <div class="header-left">
          <span class="header-title">{{ route.meta.title || '' }}</span>
        </div>
      </el-header>
      <el-main class="supply-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.supply-layout { min-height: 100vh; }

.supply-sidebar {
  background: var(--color-bg-base);
  display: flex;
  flex-direction: column;
  position: sticky;
  top: 0;
  height: 100vh;
  border-right: 1px solid var(--color-border);
}

.sidebar-brand {
  padding: 16px 20px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid #F3F4F6;
}

.brand-logo {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: #111827;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
  flex-shrink: 0;
}

.brand-name {
  font-size: 14px;
  font-weight: 700;
  color: var(--color-text-heading);
}

/* ---- Navigation ---- */
.sidebar-nav {
  flex: 1;
  overflow-y: auto;
  padding: 12px 0;
}

.nav-group { margin-bottom: 4px; }

.nav-group-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 8px 20px 4px;
  border: none;
  background: none;
  color: var(--color-text-muted);
  font-size: var(--font-size-badge);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  cursor: pointer;
}
.nav-group-label:hover { color: var(--color-text-secondary); }
.nav-group-label:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}

.nav-group-chevron {
  color: var(--color-text-muted);
  transition: transform 0.15s;
  flex-shrink: 0;
}
.nav-group-chevron.rotated { transform: rotate(90deg); }

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 7px 20px;
  margin: 1px 8px;
  border-radius: 6px;
  font-size: var(--font-size-body);
  color: var(--color-text-secondary);
  transition: background 0.1s, color 0.1s;
}

.nav-icon {
  font-size: 14px;
  width: 20px;
  text-align: center;
  flex-shrink: 0;
}
.nav-item:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-primary);
}
.nav-item:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: -2px;
}
.nav-item.active {
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-weight: 500;
}

/* ---- Footer ---- */
.sidebar-footer {
  padding: 12px 16px;
  border-top: 1px solid #F3F4F6;
}
.sidebar-user {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}
.user-avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
  flex-shrink: 0;
}
.user-info {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.user-name {
  font-size: 13px;
  color: var(--color-text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.user-tenant {
  font-size: 11px;
  color: var(--color-text-muted);
}
.logout-btn {
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  color: var(--color-text-muted);
  cursor: pointer;
}
.logout-btn:hover { color: var(--color-text-primary); }
.logout-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

/* ---- Header ---- */
.supply-header {
  background: var(--color-bg-base);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  padding: 0 28px;
  position: sticky;
  top: 0;
  z-index: 10;
}
.header-left { display: flex; align-items: center; gap: 8px; }
.header-title {
  font-size: var(--font-size-heading);
  font-weight: var(--font-weight-heading);
  color: var(--color-text-heading);
}

/* ---- Main ---- */
.supply-main {
  background: var(--color-bg-page);
  padding: 28px;
}
</style>
