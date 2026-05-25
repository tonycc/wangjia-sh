<template>
  <router-view v-if="isLoginRoute" />
  <el-container v-else class="ops-shell">
    <el-aside class="ops-sidebar" width="232px">
      <div class="ops-brand">
        <div class="ops-brand-mark">WJ</div>
        <div>
          <div class="ops-brand-title">WANGJIA AI</div>
          <div class="ops-brand-subtitle">装修渲染运营台</div>
        </div>
      </div>
      <el-menu :default-active="activePath" router class="ops-side-menu">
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
        <el-menu-item index="/config/quota">
          <el-icon><Setting /></el-icon>
          <span>配置中心</span>
        </el-menu-item>
      </el-menu>
      <div class="ops-sidebar-footer">
        <div>环境</div>
        <el-tag effect="plain" type="info">Local Mock API</el-tag>
      </div>
    </el-aside>
    <el-container class="ops-content">
      <el-header class="ops-page-header">
        <div>
          <div class="ops-header-title">{{ pageMeta.title }}</div>
          <div class="ops-header-subtitle">{{ pageMeta.subtitle }}</div>
        </div>
        <div class="ops-header-actions">
          <el-tag effect="plain" type="success">敏感信息脱敏展示</el-tag>
          <el-button :icon="Refresh" plain>运营入口</el-button>
        </div>
      </el-header>
      <el-main class="ops-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup lang="ts">
import { Brush, DataBoard, Monitor, Refresh, Setting, Tickets, User } from "@element-plus/icons-vue";
import { computed } from "vue";
import { useRoute } from "vue-router";

const route = useRoute();
const pageMetaMap = {
  "/": {
    subtitle: "跟踪任务生成、线索转化、风格模板和接口健康。",
    title: "运营概览",
  },
  "/leads": {
    subtitle: "查看咨询线索、手机号脱敏字段、跟进记录和关联渲染任务。",
    title: "线索跟进",
  },
  "/leads/detail": {
    subtitle: "查看线索详情、跟进记录和关联渲染任务。",
    title: "线索详情",
  },
  "/render-jobs": {
    subtitle: "监控渲染任务状态、失败摘要和人工恢复入口。",
    title: "渲染任务",
  },
  "/render-jobs/detail": {
    subtitle: "查看场景、资产、失败原因和重试操作边界。",
    title: "任务排查",
  },
  "/style-templates": {
    subtitle: "管理小程序展示风格、启用状态和 Prompt 摘要。",
    title: "模板配置",
  },
  "/users": {
    subtitle: "查询模拟微信用户、openid 摘要和手机号绑定状态。",
    title: "用户运营",
  },
  "/users/detail": {
    subtitle: "查看手机号绑定状态、今日额度、最近渲染任务和最近咨询线索。",
    title: "用户详情",
  },
  "/config/quota": {
    subtitle: "管理默认租户的每日免费渲染额度。",
    title: "免费额度配置",
  },
  "/config/rendering": {
    subtitle: "管理队列、渲染模式和任务过期策略。",
    title: "渲染策略配置",
  },
  "/config/feature-flags": {
    subtitle: "管理咨询线索、重试入口和订阅通知开关。",
    title: "运营开关配置",
  },
  "/config/ai-providers": {
    subtitle: "管理 AI 供应商模式、图片参数、密钥状态和测试连接。",
    title: "AI 供应商配置",
  },
  "/config/kujiale": {
    subtitle: "管理酷家乐接入模式、密钥状态和本地连接检查。",
    title: "酷家乐接入配置",
  },
};

const activePath = computed(() => {
  if (route.path.startsWith("/render-jobs")) {
    return "/render-jobs";
  }
  if (route.path.startsWith("/leads")) {
    return "/leads";
  }
  if (route.path.startsWith("/users")) {
    return "/users";
  }
  if (route.path.startsWith("/config")) {
    return "/config/quota";
  }

  return route.path;
});

const isLoginRoute = computed(() => route.path === "/login");

const pageMeta = computed(() => {
  if (route.path.startsWith("/render-jobs/")) {
    return pageMetaMap["/render-jobs/detail"];
  }
  if (route.path.startsWith("/leads/")) {
    return pageMetaMap["/leads/detail"];
  }
  if (route.path.startsWith("/users/")) {
    return pageMetaMap["/users/detail"];
  }
  if (route.path === "/config/rendering") {
    return pageMetaMap["/config/rendering"];
  }
  if (route.path === "/config/feature-flags") {
    return pageMetaMap["/config/feature-flags"];
  }
  if (route.path === "/config/ai-providers") {
    return pageMetaMap["/config/ai-providers"];
  }
  if (route.path === "/config/kujiale") {
    return pageMetaMap["/config/kujiale"];
  }

  return pageMetaMap[activePath.value as keyof typeof pageMetaMap] ?? pageMetaMap["/"];
});
</script>

<style scoped>
.ops-shell {
  min-height: 100vh;
}

.ops-sidebar {
  position: sticky;
  top: 0;
  height: 100vh;
  background: #17251d;
  color: #ffffff;
}

.ops-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 22px 18px;
  border-bottom: 1px solid rgb(255 255 255 / 10%);
}

.ops-brand-mark {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  background: #ffffff;
  border-radius: 6px;
  color: #173c2d;
  font-size: 13px;
  font-weight: 800;
}

.ops-brand-title {
  font-size: 15px;
  font-weight: 700;
  line-height: 1.2;
}

.ops-brand-subtitle {
  margin-top: 6px;
  color: #a8b8ac;
  font-size: 12px;
}

.ops-side-menu {
  border-right: 0;
  background: transparent;
}

.ops-side-menu :deep(.el-menu-item) {
  color: #d9e5dc;
}

.ops-side-menu :deep(.el-menu-item.is-active) {
  background: #234d3c;
  color: #ffffff;
}

.ops-side-menu :deep(.el-menu-item:hover) {
  background: #20362a;
}

.ops-sidebar-footer {
  position: absolute;
  right: 18px;
  bottom: 18px;
  left: 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  color: #a8b8ac;
  font-size: 12px;
}

.ops-content {
  min-width: 0;
}

.ops-page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 72px;
  padding: 0 30px;
  background: #ffffff;
  border-bottom: 1px solid #dde5d9;
}

.ops-header-title {
  font-size: 16px;
  font-weight: 700;
}

.ops-header-subtitle {
  margin-top: 4px;
  color: #667166;
  font-size: 12px;
}

.ops-header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.ops-main {
  padding: 24px 30px 40px;
  background: #f4f6f1;
}
</style>
