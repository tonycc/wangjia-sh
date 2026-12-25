<script setup lang="ts">
import { type Component, computed, ref, markRaw, onMounted, onBeforeUnmount, watch } from "vue";
import { type RouteLocationNormalizedLoaded, type RouteLocationRaw, useRouter, useRoute } from "vue-router";
import { useAuthStore } from "../stores/auth";
import { useIdentityStore } from "../stores/identity";
import {
  DataAnalysis,
  Picture,
  Document,
  User,
  Brush,
  Setting,
  Folder,
  PriceTag,
  Grid,
  Key,
  UserFilled,
  Link,
  Refresh,
  OfficeBuilding,
  Management,
  Share,
  ChatDotRound,
  EditPen,
  Stamp,
  Operation,
  Message,
} from "@element-plus/icons-vue";
import SupportWidget from "../components/support/SupportWidget.vue";
import { useNavigationStore } from "../stores/navigation";
import { useWorkflowStore } from "../stores/workflow";

const icons = {
  DataAnalysis, Picture, Document, User, Brush, Setting,
  Folder, PriceTag, Grid,
  Key, UserFilled, Link, Refresh, OfficeBuilding, Management, Share, ChatDotRound, EditPen, Message,
  Stamp, Operation,
};
for (const v of Object.values(icons)) markRaw(v);

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();
const identity = useIdentityStore();
const navigation = useNavigationStore();
const workflow = useWorkflowStore();

interface MenuGroup {
  key: string;
  label: string;
  items: MenuItem[];
  collapsed: boolean;
}

interface MenuItem {
  key: string;
  path: string;
  label: string;
  icon?: Component;
  permission?: string | string[];
  module?: string | string[];
  /** 待办徽标来源：review=产品审核待我审核数 */
  badge?: "review";
}

interface HeaderBackConfig {
  label: string | ((route: RouteLocationNormalizedLoaded) => string);
  to: RouteLocationRaw | ((route: RouteLocationNormalizedLoaded) => RouteLocationRaw);
  show?: (route: RouteLocationNormalizedLoaded) => boolean;
}

const menuGroups = ref<MenuGroup[]>([
  {
    key: "group:overview",
    label: "概览",
    collapsed: false,
    items: [
      { key: "item:/supply/admin", path: "/supply/admin", label: "概览", icon: DataAnalysis, permission: "overview:read" },
    ],
  },
  {
    key: "group:business",
    label: "业务管理",
    collapsed: false,
    items: [
      { key: "item:/supply/admin/render-jobs", path: "/supply/admin/render-jobs", label: "渲染任务", icon: Picture, permission: "render:job:read", module: "render" },
      { key: "item:/supply/admin/plan-layouts", path: "/supply/admin/plan-layouts", label: "户型布局", icon: OfficeBuilding, permission: "ops:plan_layout:write", module: "render" },
      { key: "item:/admin/design-assets", path: "/admin/design-assets", label: "3D 家具库", icon: Picture, permission: "design_asset:read", module: "render" },
      { key: "item:/admin/plan-furniture", path: "/admin/plan-furniture", label: "2D 家具库", icon: Grid, permission: "design_asset:read", module: "render" },
      { key: "item:/supply/admin/style-templates", path: "/supply/admin/style-templates", label: "设计风格", icon: Brush, permission: "style:manage", module: "render" },
      { key: "item:/supply/admin/leads", path: "/supply/admin/leads", label: "线索管理", icon: Document, permission: "admin:leads:write", module: "ops" },
      { key: "item:/supply/admin/users", path: "/supply/admin/users", label: "用户管理", icon: User, permission: "admin:user:read", module: "ops" },
    ],
  },
  {
    key: "group:project",
    label: "项目管理",
    collapsed: false,
    items: [
      { key: "item:/supply/projects", path: "/supply/projects", label: "项目列表", icon: Folder, permission: "project:read", module: "project" },
      { key: "item:/supply/quantities", path: "/supply/quantities", label: "算量单列表", icon: DataAnalysis, permission: "quantity:read", module: "project" },
      { key: "item:/supply/quantities/sync-records", path: "/supply/quantities/sync-records", label: "同步记录", icon: Refresh, permission: "quantity:sync:read", module: "project" },
    ],
  },
  {
    key: "group:supplier",
    label: "供应商管理",
    collapsed: false,
    items: [
      { key: "item:/supply/brand-parties/product", path: "/supply/brand-parties/product", label: "产品供应商", icon: OfficeBuilding, permission: "brand_party:manage", module: "supplier" },
      { key: "item:/supply/brand-parties/design", path: "/supply/brand-parties/design", label: "设计供应商", icon: Brush, permission: "brand_party:manage", module: "supplier" },
      { key: "item:/supply/supplier-accounts", path: "/supply/supplier-accounts", label: "内部账号", icon: User, permission: "brand_party:account:own:manage", module: "supplier" },
    ],
  },
  {
    key: "group:material",
    label: "物料中心",
    collapsed: false,
    items: [
      { key: "item:/supply/materials/categories", path: "/supply/materials/categories", label: "类目管理", icon: Folder, permission: "material:category:manage", module: "material" },
      { key: "item:/supply/materials/tags", path: "/supply/materials/tags", label: "标签管理", icon: PriceTag, permission: "material:tag:manage", module: "material" },
      { key: "item:/supply/materials/brands", path: "/supply/materials/brands", label: "品牌管理", icon: PriceTag, permission: "material:brand:manage", module: "material" },
      { key: "item:/supply/materials/products", path: "/supply/materials/products", label: "产品管理", icon: Grid, permission: ["material:product:manage", "material:write", "material:own:write"], module: "material" },
    ],
  },
  {
    key: "group:review",
    label: "审核中心",
    collapsed: false,
    items: [
      { key: "item:/supply/materials/reviews", path: "/supply/materials/reviews", label: "产品审核", icon: Stamp, permission: "material:product:review", module: "material", badge: "review" },
    ],
  },
  {
    key: "group:support",
    label: "客服工单",
    collapsed: false,
    items: [
      { key: "item:/supply/admin/support", path: "/supply/admin/support", label: "工单列表", icon: ChatDotRound, permission: "support:reply", module: "support" },
    ],
  },
  {
    key: "group:system",
    label: "系统设置",
    collapsed: false,
    items: [
      { key: "item:/supply/admin/config", path: "/supply/admin/config", label: "运营配置", icon: Setting, permission: "admin:config:write", module: ["render", "ops"] },
      { key: "item:/supply/admin/config/sms", path: "/supply/admin/config/sms", label: "短信配置", icon: Message, permission: "admin:config:write", module: ["render", "ops"] },
      { key: "item:/supply/settings/profile", path: "/supply/settings/profile", label: "基础信息", icon: Management, permission: "tenant:profile:manage" },
      { key: "item:/supply/settings/navigation", path: "/supply/settings/navigation", label: "菜单管理", icon: EditPen, permission: "tenant:navigation:manage" },
      { key: "item:/supply/settings/organization", path: "/supply/settings/organization", label: "组织架构", icon: Share, permission: "tenant:organization:manage" },
      { key: "item:/supply/settings/workflows", path: "/supply/settings/workflows", label: "审批配置", icon: Operation, permission: "workflow:config:manage" },
      { key: "item:/supply/permissions", path: "/supply/permissions", label: "权限目录", icon: Document, permission: "tenant:permission:read" },
      { key: "item:/supply/roles", path: "/supply/roles", label: "角色管理", icon: Key, permission: "tenant:role:manage" },
      { key: "item:/supply/users", path: "/supply/users", label: "用户管理", icon: UserFilled, permission: "tenant:user:manage" },
      { key: "item:/supply/users/sessions", path: "/supply/users/sessions", label: "用户会话", icon: Link, permission: "tenant:session:manage" },
    ],
  },
]);

const orderedMenuGroups = computed(() => navigation.sortGroups(menuGroups.value));

function menuLabel(key: string, fallback: string) {
  return navigation.labelFor(key, fallback);
}

watch(
  () => identity.tenantId,
  (tenantId) => {
    if (tenantId) navigation.load(tenantId).catch(() => undefined);
    else navigation.reset();
  },
  { immediate: true },
);

watch(
  () => [identity.tenantId, identity.me?.permissions?.length ?? 0] as const,
  ([tenantId]) => {
    if (tenantId) void workflow.refreshPendingCount();
    else workflow.reset();
  },
  { immediate: true },
);

function badgeCount(item: MenuItem): number {
  return item.badge === "review" ? workflow.pendingCount : 0;
}

function formatBadge(count: number): string {
  return count > 99 ? "99+" : String(count);
}

function toggleGroup(groupKey: string) {
  const target = menuGroups.value.find((group) => group.key === groupKey);
  if (target) target.collapsed = !target.collapsed;
}

function isItemVisible(item: MenuItem): boolean {
  if (item.permission) {
    const codes = Array.isArray(item.permission) ? item.permission : [item.permission];
    if (!codes.some((code) => identity.hasPermission(code))) return false;
  }
  if (item.module) {
    const codes = Array.isArray(item.module) ? item.module : [item.module];
    if (!codes.some((c) => identity.hasModule(c))) return false;
  }
  return true;
}

function hasVisibleItems(group: MenuGroup): boolean {
  return group.items.some(isItemVisible);
}

const activePath = computed(() => {
  const p = route.path;
  let best = "";
  for (const group of menuGroups.value) {
    for (const item of group.items) {
      if (p.startsWith(item.path) && item.path.length > best.length) {
        best = item.path;
      }
    }
  }
  return best || "/supply/admin";
});

async function handleLogout() {
  await auth.logout();
  router.replace("/login");
}

const username = computed(
  () => identity.me?.display_name || identity.me?.email || identity.me?.phone || "用户",
);
const companyName = computed(() => identity.me?.organization_name || "");

const userInitial = computed(() => username.value.charAt(0).toUpperCase());
const isFullBleed = computed(() => Boolean(route.meta?.fullBleed));
const headerBack = computed(() => {
  const config = route.meta.backTo as HeaderBackConfig | undefined;
  if (!config || (config.show && !config.show(route))) return undefined;
  return config;
});
const headerBackLabel = computed(() => {
  const config = headerBack.value;
  if (!config) return "";
  return typeof config.label === "function" ? config.label(route) : config.label;
});
const headerTitle = computed(() => {
  const navigationKey = typeof route.meta.navigationKey === "string" ? route.meta.navigationKey : "";
  if (navigationKey) {
    for (const group of menuGroups.value) {
      const item = group.items.find((entry) => entry.key === navigationKey);
      if (item) return menuLabel(item.key, item.label);
    }
  }
  const metaTitle = typeof route.meta.title === "string" ? route.meta.title : "";
  for (const group of menuGroups.value) {
    for (const item of group.items) {
      if (item.path === activePath.value && item.label === metaTitle) {
        return menuLabel(item.key, item.label);
      }
    }
  }
  return metaTitle;
});

function goHeaderBack() {
  const config = headerBack.value;
  if (!config) return;
  const target = typeof config.to === "function" ? config.to(route) : config.to;
  router.push(target);
}

const userMenuOpen = ref(false);
function toggleUserMenu() {
  userMenuOpen.value = !userMenuOpen.value;
}
function closeUserMenu() {
  userMenuOpen.value = false;
}

function onDocClick(e: MouseEvent) {
  const el = (e.target as HTMLElement).closest?.(".header-user-menu");
  if (!el) userMenuOpen.value = false;
}
onMounted(() => document.addEventListener("click", onDocClick));
onBeforeUnmount(() => document.removeEventListener("click", onDocClick));
</script>

<template>
  <el-container class="supply-layout">
    <el-aside class="supply-sidebar" width="240px">
      <div class="sidebar-brand">
        <div class="brand-logo">WJ</div>
        <span class="brand-name">WANGJIA AI</span>
      </div>

      <div class="sidebar-nav">
        <template v-for="group in orderedMenuGroups" :key="group.key">
          <div v-if="hasVisibleItems(group)" class="nav-group">
            <button class="nav-group-label" @click="toggleGroup(group.key)" :aria-expanded="!group.collapsed">
              <span>{{ menuLabel(group.key, group.label) }}</span>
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
                  v-if="isItemVisible(item)"
                  :to="item.path"
                  class="nav-item"
                  :class="{ active: activePath === item.path }"
                >
                  <component :is="item.icon" v-if="item.icon" class="nav-icon" />
                  <span class="nav-label">{{ menuLabel(item.key, item.label) }}</span>
                  <span
                    v-if="badgeCount(item) > 0"
                    class="nav-badge"
                    data-field="nav-badge"
                    :aria-label="`${badgeCount(item)} 个待办`"
                  >{{ formatBadge(badgeCount(item)) }}</span>
                </router-link>
              </template>
            </template>
          </div>
        </template>
      </div>

    </el-aside>

    <el-container>
      <el-header class="supply-header" height="48px">
        <div class="header-left">
          <button v-if="headerBack" class="header-back-button" @click="goHeaderBack">
            <span aria-hidden="true">‹</span>
            {{ headerBackLabel }}
          </button>
          <span class="header-title">{{ headerTitle }}</span>
        </div>
        <div class="header-right">
          <span v-if="companyName" class="header-company" :title="companyName">{{ companyName }}</span>
          <div class="header-user-menu">
            <button class="header-user-btn" @click="toggleUserMenu">
              <div class="user-avatar">{{ userInitial }}</div>
              <span class="user-name">{{ username }}</span>
              <svg class="dropdown-arrow" :class="{ open: userMenuOpen }" width="12" height="12" viewBox="0 0 12 12">
                <path d="M3 5L6 8L9 5" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round"/>
              </svg>
            </button>
            <div v-if="userMenuOpen" class="user-dropdown">
              <div class="dropdown-user-info">
                <span class="dropdown-name">{{ username }}</span>
                <span v-if="companyName" class="dropdown-tenant">{{ companyName }}</span>
              </div>
              <div class="dropdown-divider"></div>
              <button class="dropdown-item" @click="closeUserMenu(); router.push('/supply/sessions')">我的会话</button>
              <button class="dropdown-item logout" @click="handleLogout">退出登录</button>
            </div>
          </div>
        </div>
      </el-header>
      <el-main class="supply-main" :class="{ 'full-bleed': isFullBleed }">
        <router-view />
      </el-main>
    </el-container>
    <SupportWidget />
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
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}
.nav-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nav-badge {
  margin-left: auto;
  min-width: 18px;
  padding: 0 6px;
  border-radius: var(--radius-tag);
  background: var(--color-danger);
  color: var(--color-bg-base);
  font-size: var(--font-size-badge);
  font-weight: 600;
  line-height: 18px;
  text-align: center;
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

/* ---- Header ---- */
.supply-header {
  background: var(--color-bg-base);
  border-bottom: 1px solid var(--color-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  position: sticky;
  top: 0;
  z-index: 10;
}
.header-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.header-back-button {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 8px 0 6px;
  border: 0;
  border-radius: 6px;
  color: var(--color-text-secondary);
  background: transparent;
  font-size: var(--font-size-body);
  font-weight: var(--font-weight-title);
  cursor: pointer;
}
.header-back-button span {
  font-size: 20px;
  line-height: 1;
}
.header-back-button:hover {
  color: var(--color-primary);
  background: var(--color-primary-light);
}
.header-title {
  font-size: 18px;
  font-weight: var(--font-weight-heading);
  color: var(--color-text-heading);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.header-right { display: flex; align-items: center; gap: 14px; }
.header-company {
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--color-text-secondary);
}

/* ---- User Menu ---- */
.header-user-menu { position: relative; }
.header-user-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 8px;
  border: none;
  border-radius: 6px;
  background: none;
  cursor: pointer;
  color: var(--color-text-secondary);
  transition: background 0.1s;
}
.header-user-btn:hover { background: var(--color-bg-subtle); }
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
.header-user-btn .user-name {
  font-size: 13px;
  color: var(--color-text-primary);
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dropdown-arrow {
  color: var(--color-text-muted);
  transition: transform 0.15s;
}
.dropdown-arrow.open { transform: rotate(180deg); }

.user-dropdown {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  min-width: 180px;
  background: var(--color-bg-base);
  border: 1px solid var(--color-border);
  border-radius: 8px;
  box-shadow: 0 4px 16px rgba(0,0,0,0.08);
  padding: 4px 0;
  z-index: 100;
}
.dropdown-user-info {
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.dropdown-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--color-text-primary);
}
.dropdown-tenant {
  font-size: 11px;
  color: var(--color-text-muted);
}
.dropdown-divider {
  height: 1px;
  background: var(--color-border);
  margin: 4px 0;
}
.dropdown-item {
  display: block;
  width: 100%;
  padding: 8px 14px;
  border: none;
  background: none;
  font-size: 13px;
  color: var(--color-text-secondary);
  text-align: left;
  cursor: pointer;
}
.dropdown-item:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text-primary);
}
.dropdown-item.logout { color: #EF4444; }
.dropdown-item.logout:hover { background: #FEF2F2; color: #DC2626; }

/* ---- Main ---- */
.supply-main {
  background: var(--color-bg-page);
  padding: 10px 14px 18px;
}

.supply-main.full-bleed {
  padding: 0;
  height: calc(100vh - 48px);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
</style>
