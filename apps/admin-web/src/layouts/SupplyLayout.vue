<script setup lang="ts">
import { computed } from "vue";
import { useRouter, useRoute } from "vue-router";
import { useAuthStore } from "../stores/auth";
import { useIdentityStore } from "../stores/identity";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();
const identity = useIdentityStore();

interface MenuItem {
  path: string;
  label: string;
  permission?: string;
}

const allMenuItems: MenuItem[] = [
  { path: "/supply", label: "工作台" },
  { path: "/supply/materials/list", label: "材料库", permission: "material:read" },
  { path: "/supply/materials/categories", label: "类目管理", permission: "material:write" },
  { path: "/supply/materials/brands", label: "品牌管理", permission: "material:write" },
  { path: "/supply/materials/products", label: "产品管理", permission: "material:write" },
  { path: "/supply/materials/skus", label: "SKU 管理", permission: "material:write" },
  { path: "/supply/materials/price-lists", label: "价格表", permission: "material:price:write" },
  { path: "/supply/roles", label: "角色管理", permission: "tenant:role:manage" },
  { path: "/supply/members", label: "成员授权", permission: "tenant:member:manage" },
  { path: "/supply/members/sessions", label: "成员会话", permission: "tenant:member:manage" },
  { path: "/supply/quote/list", label: "报价管理", permission: "quote:read" },
  { path: "/supply/sessions", label: "我的会话" },
];

const visibleMenuItems = computed(() =>
  allMenuItems.filter(
    (item) => !item.permission || identity.hasPermission(item.permission),
  ),
);

const activePath = computed(() => {
  const p = route.path;
  if (p === "/supply") return p;
  for (const item of allMenuItems) {
    if (item.path !== "/supply" && p.startsWith(item.path)) return item.path;
  }
  return p;
});

async function handleLogout() {
  await auth.logout();
  router.replace("/login");
}

const username = computed(
  () => identity.me?.display_name || identity.me?.username || "用户",
);
</script>

<template>
  <el-container class="supply-layout">
    <el-aside class="supply-sidebar" width="232px">
      <div class="sidebar-brand">
        <div class="brand-logo">WJ</div>
        <div>
          <div class="brand-name">WANGJIA AI</div>
          <div class="brand-sub">供应链后台</div>
        </div>
      </div>
      <el-menu
        :default-active="activePath"
        router
        class="sidebar-menu"
        background-color="#17251d"
        text-color="rgba(255,255,255,0.7)"
        active-text-color="#fff"
      >
        <el-menu-item
          v-for="item in visibleMenuItems"
          :key="item.path"
          :index="item.path"
        >
          {{ item.label }}
        </el-menu-item>
      </el-menu>
      <div class="sidebar-footer">
        <div class="sidebar-user">
          <span class="user-name">{{ username }}</span>
          <span class="user-tenant">{{ identity.tenant?.name }}</span>
        </div>
        <el-button text size="small" class="logout-btn" @click="handleLogout">
          退出登录
        </el-button>
      </div>
    </el-aside>
    <el-container>
      <el-header class="supply-header" height="56px">
        <span class="header-title">供应链管理</span>
      </el-header>
      <el-main class="supply-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.supply-layout {
  min-height: 100vh;
}
.supply-sidebar {
  background: #17251d;
  display: flex;
  flex-direction: column;
  position: sticky;
  top: 0;
  height: 100vh;
}
.sidebar-brand {
  padding: 20px 16px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid rgba(255,255,255,0.08);
}
.brand-logo {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: rgba(255,255,255,0.1);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  font-weight: 700;
  flex-shrink: 0;
}
.brand-name {
  font-size: 14px;
  font-weight: 700;
  color: #fff;
}
.brand-sub {
  font-size: 11px;
  color: rgba(255,255,255,0.5);
}
.sidebar-menu {
  flex: 1;
  border-right: 0;
  padding-top: 8px;
}
.sidebar-footer {
  padding: 16px;
  border-top: 1px solid rgba(255,255,255,0.08);
}
.sidebar-user {
  display: flex;
  flex-direction: column;
  margin-bottom: 8px;
}
.user-name {
  font-size: 13px;
  color: rgba(255,255,255,0.9);
}
.user-tenant {
  font-size: 11px;
  color: rgba(255,255,255,0.5);
}
.logout-btn {
  color: rgba(255,255,255,0.5) !important;
  padding: 0;
}
.supply-header {
  background: #fff;
  border-bottom: 1px solid #dde5d9;
  display: flex;
  align-items: center;
  padding: 0 24px;
}
.header-title {
  font-size: 15px;
  font-weight: 600;
  color: #202722;
}
.supply-main {
  background: #f4f6f1;
  padding: 24px;
}
</style>
