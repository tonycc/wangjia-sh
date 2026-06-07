<script setup lang="ts">
import { useRouter } from "vue-router";
import { useAuthStore } from "../../stores/auth";
import { useIdentityStore } from "../../stores/identity";

const router = useRouter();
const auth = useAuthStore();
const identity = useIdentityStore();

const isTenant = identity.isTenant;
const isPlatform = identity.isPlatform;

async function selectEntry(targetClientId: string) {
  try {
    await auth.switchEntry({ target_client_id: targetClientId });
    await identity.loadIdentity();
    if (targetClientId === "platform-admin-web") {
      router.replace("/platform");
    } else {
      router.replace("/supply");
    }
  } catch {
    // Switch failed, stay on this page
  }
}

function goToPlatform() {
  if (isPlatform) {
    router.replace("/platform");
  } else {
    selectEntry("platform-admin-web");
  }
}

function goToSupply() {
  if (isTenant) {
    router.replace("/supply");
  } else {
    selectEntry("supply-web");
  }
}
</script>

<template>
  <div class="select-page">
    <div class="select-card">
      <h2>选择入口</h2>
      <p class="select-hint">选择要进入的后台系统</p>
      <div class="entry-list">
        <el-card
          v-if="isPlatform || identity.clientId === 'platform-admin-web'"
          class="entry-item"
          shadow="hover"
          @click="goToPlatform"
        >
          <div class="entry-icon">P</div>
          <div>
            <div class="entry-name">平台管理后台</div>
            <div class="entry-desc">管理租户、模块授权、平台配置</div>
          </div>
        </el-card>
        <el-card
          v-if="isTenant || identity.clientId === 'supply-web'"
          class="entry-item"
          shadow="hover"
          @click="goToSupply"
        >
          <div class="entry-icon">S</div>
          <div>
            <div class="entry-name">供应链后台</div>
            <div class="entry-desc">管理材料、报价、分析</div>
          </div>
        </el-card>
      </div>
    </div>
  </div>
</template>

<style scoped>
.select-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f4f6f1;
}
.select-card {
  width: 440px;
  padding: 40px;
  background: #fff;
  border: 1px solid #dde5d9;
  border-radius: 8px;
}
.select-card h2 {
  font-size: 20px;
  font-weight: 700;
  color: #202722;
  margin: 0 0 8px;
}
.select-hint {
  color: #667166;
  font-size: 14px;
  margin: 0 0 24px;
}
.entry-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.entry-item {
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 16px;
}
.entry-icon {
  width: 48px;
  height: 48px;
  border-radius: 8px;
  background: #17251d;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  font-weight: 700;
  flex-shrink: 0;
}
.entry-name {
  font-size: 15px;
  font-weight: 600;
  color: #202722;
}
.entry-desc {
  font-size: 13px;
  color: #667166;
  margin-top: 2px;
}
</style>
