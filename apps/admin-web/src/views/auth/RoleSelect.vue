<script setup lang="ts">
import { useRoute, useRouter } from "vue-router";
import { isCompatibleRedirect, visibleLoginRoles, type LoginRole } from "./loginRoles";

const route = useRoute();
const router = useRouter();

function enter(role: LoginRole) {
  const raw = route.query.redirect;
  const redirect = typeof raw === "string" && isCompatibleRedirect(raw, role.clientId) ? raw : "";
  router.push(redirect ? { path: role.path, query: { redirect } } : role.path);
}
</script>

<template>
  <div class="login-page">
    <div class="role-card">
      <div class="login-brand">
        <div class="login-logo">WJ</div>
        <h1>WANGJIA AI</h1>
        <p>请选择登录角色</p>
      </div>
      <div class="role-list">
        <button
          v-for="role in visibleLoginRoles"
          :key="role.code"
          type="button"
          class="role-option"
          @click="enter(role)"
        >
          <span class="role-name">{{ role.name }}</span>
          <span class="role-desc">{{ role.description }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--color-bg-page);
}
.role-card {
  width: 440px;
  padding: 48px 40px;
  background: var(--color-bg-base);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}
.login-brand {
  text-align: center;
  margin-bottom: 28px;
}
.login-logo {
  width: 56px;
  height: 56px;
  margin: 0 auto 12px;
  background: var(--color-text-heading);
  color: var(--color-bg-base);
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: var(--font-weight-heading);
}
.login-brand h1 {
  font-size: var(--font-size-heading);
  font-weight: var(--font-weight-heading);
  color: var(--color-text-heading);
  margin: 0 0 4px;
}
.login-brand p {
  font-size: var(--font-size-body);
  color: var(--color-text-muted);
  margin: 0;
}
.role-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.role-option {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  width: 100%;
  padding: 12px 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-base);
  text-align: left;
  cursor: pointer;
}
.role-option:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}
.role-option:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}
.role-name {
  font-size: var(--font-size-title);
  font-weight: var(--font-weight-title);
  color: var(--color-text-heading);
}
.role-desc {
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
}
</style>
