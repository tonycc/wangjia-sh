<script setup lang="ts">
import { ref, onMounted } from "vue";
import { useRouter } from "vue-router";
import { useAuthStore } from "../../stores/auth";
import { useIdentityStore } from "../../stores/identity";
import { ApiClientError, type LoginRequest } from "../../api/client";
import { takePendingLogin } from "./pendingLogin";

const router = useRouter();
const auth = useAuthStore();
const identity = useIdentityStore();

const isSubmitting = ref(false);
const errorMsg = ref("");

interface TenantOption {
  tenant_id: string;
  tenant_name: string;
  roles: string[];
}

const options = ref<TenantOption[]>([]);

// Tenant selection is only reached from the tenant (supply-web) login flow.
const clientId = "supply-web";
const pending = takePendingLogin();
const account = pending?.account || "";
const password = pending?.password || "";
const entryRole = pending?.entryRole;

function returnToLogin() {
  const stored = pending?.returnPath || "";
  if (stored.startsWith("/login/") && !stored.startsWith("//")) {
    router.replace(stored);
    return;
  }
  router.replace({ name: "login-home" });
}

function tenantOptionsFrom(message: string): TenantOption[] {
  const jsonStart = message.indexOf("{");
  if (jsonStart < 0) return [];
  const parsed = tryParseJson(message.slice(jsonStart));
  if (!parsed || !Array.isArray(parsed.available_tenants)) return [];
  return parsed.available_tenants as TenantOption[];
}

onMounted(async () => {
  if (!account || !password) {
    returnToLogin();
    return;
  }

  try {
    const req: LoginRequest = {
      account,
      password,
      client_id: clientId,
      entry_role: entryRole && entryRole !== "platform-admin" ? entryRole : undefined,
    };
    await auth.login(req);
    await identity.loadIdentity();
    router.replace("/supply");
  } catch (err: unknown) {
    if (err instanceof ApiClientError) {
      const tenants = tenantOptionsFrom(err.message);
      if (tenants.length > 0) {
        options.value = tenants;
        return;
      }
      errorMsg.value = err.message;
    }
    returnToLogin();
  }
});

async function selectTenant(tenantId: string) {
  isSubmitting.value = true;
  try {
    const req: LoginRequest = {
      account,
      password,
      client_id: clientId,
      tenant_id: tenantId,
      entry_role: entryRole && entryRole !== "platform-admin" ? entryRole : undefined,
    };
    await auth.login(req);
    await identity.loadIdentity();
    router.replace("/supply");
  } catch {
    errorMsg.value = "选择租户失败，请重试";
  } finally {
    isSubmitting.value = false;
  }
}

function tryParseJson(str: string): Record<string, unknown> | null {
  try {
    const parsed = JSON.parse(str);
    return typeof parsed === "object" && parsed !== null ? parsed as Record<string, unknown> : null;
  } catch {
    return null;
  }
}
</script>

<template>
  <div class="select-page">
    <div class="select-card">
      <h2>选择租户</h2>
      <p class="select-hint">您的账号关联了多个租户，请选择要进入的租户</p>
      <el-alert v-if="errorMsg" :title="errorMsg" type="error" class="mb-16" />
      <div class="tenant-list">
        <el-card
          v-for="opt in options"
          :key="opt.tenant_id"
          class="tenant-item"
          shadow="hover"
          @click="selectTenant(opt.tenant_id)"
        >
          <span class="tenant-name">{{ opt.tenant_name }}</span>
        </el-card>
      </div>
      <el-button
        class="back-btn"
        :loading="isSubmitting"
        @click="returnToLogin"
      >
        返回登录
      </el-button>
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
.tenant-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 20px;
}
.tenant-item {
  cursor: pointer;
  padding: 12px 16px;
}
.tenant-name {
  font-size: 15px;
  font-weight: 600;
  color: #202722;
}
.back-btn {
  width: 100%;
}
.mb-16 {
  margin-bottom: 16px;
}
</style>
