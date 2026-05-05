<template>
  <el-container class="admin-shell">
    <el-aside class="admin-sidebar" width="224px">
      <div class="brand-block">
        <div class="brand-title">AI 装修</div>
        <div class="brand-subtitle">运营管理端</div>
      </div>
      <el-menu :default-active="activePath" router class="side-menu">
        <el-menu-item index="/">
          <el-icon><DataBoard /></el-icon>
          <span>Dashboard</span>
        </el-menu-item>
        <el-menu-item index="/render-jobs">
          <el-icon><Monitor /></el-icon>
          <span>渲染任务</span>
        </el-menu-item>
        <el-menu-item index="/style-templates">
          <el-icon><Brush /></el-icon>
          <span>风格模板</span>
        </el-menu-item>
        <el-menu-item index="/leads">
          <el-icon><Tickets /></el-icon>
          <span>线索管理</span>
        </el-menu-item>
        <el-menu-item index="/users">
          <el-icon><User /></el-icon>
          <span>用户列表</span>
        </el-menu-item>
      </el-menu>
    </el-aside>
    <el-container>
      <el-header class="admin-header">
        <div>
          <div class="header-title">AI 装修渲染平台</div>
          <div class="header-subtitle">MVP 运营工作台</div>
        </div>
        <el-tag effect="plain" type="success">Mock API</el-tag>
      </el-header>
      <el-main class="admin-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup lang="ts">
import { Brush, DataBoard, Monitor, Tickets, User } from "@element-plus/icons-vue";
import { computed } from "vue";
import { useRoute } from "vue-router";

const route = useRoute();
const activePath = computed(() => {
  if (route.path.startsWith("/render-jobs")) {
    return "/render-jobs";
  }

  return route.path;
});
</script>

<style scoped>
.admin-shell {
  min-height: 100vh;
}

.admin-sidebar {
  background: #17251d;
  color: #ffffff;
}

.brand-block {
  padding: 22px 20px;
  border-bottom: 1px solid rgb(255 255 255 / 10%);
}

.brand-title {
  font-size: 20px;
  font-weight: 700;
  line-height: 1.2;
}

.brand-subtitle {
  margin-top: 6px;
  color: #a8b8ac;
  font-size: 12px;
}

.side-menu {
  border-right: 0;
  background: transparent;
}

.side-menu :deep(.el-menu-item) {
  color: #d9e5dc;
}

.side-menu :deep(.el-menu-item.is-active) {
  background: #234d3c;
  color: #ffffff;
}

.side-menu :deep(.el-menu-item:hover) {
  background: #20362a;
}

.admin-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 68px;
  padding: 0 28px;
  background: #ffffff;
  border-bottom: 1px solid #dde5d9;
}

.header-title {
  font-size: 16px;
  font-weight: 700;
}

.header-subtitle {
  margin-top: 4px;
  color: #667166;
  font-size: 12px;
}

.admin-main {
  padding: 26px 28px 40px;
  background: #f4f6f1;
}
</style>
