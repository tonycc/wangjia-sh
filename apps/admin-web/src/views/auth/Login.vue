<script setup lang="ts">
import { ref, computed } from "vue";
import { useRouter, useRoute } from "vue-router";
import { useAuthStore } from "../../stores/auth";
import { useIdentityStore } from "../../stores/identity";
import { getErrorMessage, type LoginRequest } from "../../api/client";
import { isCompatibleRedirect, type LoginRole } from "./loginRoles";
import { stashPendingLogin } from "./pendingLogin";

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();
const identity = useIdentityStore();

const form = ref<{ account: string; password: string }>({ account: "", password: "" });
const isSubmitting = ref(false);
const errorMessage = ref("");
// client_id is bound to the route (entry), not a user-editable query param.
const clientId = computed(() => (route.meta.clientId as string) || "supply-web");
const loginRole = computed(() => (route.meta.loginRole as string) || "");
const loginRoleCode = computed(() => route.meta.loginRoleCode as LoginRole["code"] | undefined);
const entrySubtitle = computed(() =>
  loginRole.value ? `${loginRole.value}登录` : "AI 装修渲染平台",
);

const rules = {
  account: [{ required: true, message: "请输入登录账号", trigger: "blur" }],
  password: [{ required: true, message: "请输入密码", trigger: "blur" }],
};

async function submit() {
  errorMessage.value = "";
  const account = form.value.account.trim();
  if (!account) {
    errorMessage.value = "请输入登录账号";
    return;
  }
  if (!form.value.password) {
    errorMessage.value = "请输入密码";
    return;
  }
  isSubmitting.value = true;
  try {
    const entryRole = loginRoleCode.value;
    const req: LoginRequest = {
      account,
      password: form.value.password,
      client_id: clientId.value,
    };
    if (entryRole && entryRole !== "platform-admin") req.entry_role = entryRole;
    const resp = await auth.login(req);
    if (resp.subject.subject_scope === "tenant") {
      await identity.loadIdentity();
      const redirect = getSafeRedirect();
      router.replace(redirect || "/supply");
    } else {
      await identity.loadIdentity();
      const redirect = getSafeRedirect();
      router.replace(redirect || "/platform");
    }
  } catch (err) {
    const msg = getErrorMessage(err, "登录失败");
    if (msg.includes("TENANT_SELECTION_REQUIRED")) {
      const entryRole = loginRoleCode.value;
      stashPendingLogin({
        account: form.value.account.trim(),
        password: form.value.password,
        returnPath: route.fullPath,
        entryRole: entryRole && entryRole !== "platform-admin" ? entryRole : undefined,
      });
      router.replace({ name: "tenant-select" });
      return;
    }
    errorMessage.value = msg;
  } finally {
    isSubmitting.value = false;
  }
}

function getSafeRedirect(): string | null {
  const raw = route.query.redirect;
  const client = clientId.value === "platform-admin-web" ? "platform-admin-web" : "supply-web";
  if (typeof raw !== "string" || !isCompatibleRedirect(raw, client)) return null;
  return raw;
}

function backToRoles() {
  const redirect = route.query.redirect;
  router.replace(
    typeof redirect === "string"
      ? { name: "login-home", query: { redirect } }
      : { name: "login-home" },
  );
}
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <div class="login-logo">WJ</div>
        <h1>WANGJIA AI</h1>
        <p>{{ entrySubtitle }}</p>
      </div>
      <el-form
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="submit"
      >
        <el-form-item label="登录账号" prop="account">
          <el-input v-model="form.account" placeholder="用户名、邮箱或手机号" autocomplete="username" />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            placeholder="输入密码"
            show-password
          />
        </el-form-item>
        <el-alert
          v-if="errorMessage"
          :title="errorMessage"
          type="error"
          show-icon
          class="login-error"
        />
        <el-button
          type="primary"
          class="login-submit"
          :loading="isSubmitting"
          @click="submit"
        >
          登录
        </el-button>
        <button type="button" class="login-switch" @click="backToRoles">选择其他角色</button>
      </el-form>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #F9FAFB;
}
.login-card {
  width: 400px;
  padding: 48px 40px;
  background: #fff;
  border: 1px solid #E5E7EB;
  border-radius: 10px;
}
.login-brand {
  text-align: center;
  margin-bottom: 32px;
}
.login-logo {
  width: 56px;
  height: 56px;
  margin: 0 auto 12px;
  background: #111827;
  color: #fff;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 700;
}
.login-brand h1 {
  font-size: 20px;
  font-weight: 700;
  color: #111827;
  margin: 0 0 4px;
}
.login-brand p {
  font-size: 13px;
  color: #9CA3AF;
  margin: 0;
}
.login-error {
  margin-bottom: 16px;
}
.login-submit {
  width: 100%;
}
.login-switch {
  display: block;
  width: 100%;
  margin-top: 12px;
  border: 0;
  background: transparent;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
  cursor: pointer;
}
.login-switch:hover { color: var(--color-primary); }
</style>
