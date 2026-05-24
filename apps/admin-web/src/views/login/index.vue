<template>
  <main class="login-page">
    <section class="login-panel">
      <div class="login-brand">
        <div class="login-brand-mark">WJ</div>
        <div>
          <div class="login-brand-title">WANGJIA AI</div>
          <div class="login-brand-subtitle">装修渲染运营台</div>
        </div>
      </div>

      <el-form
        ref="formRef"
        class="login-form"
        :model="form"
        :rules="rules"
        label-position="top"
        @submit.prevent="handleLogin"
      >
        <h1 class="login-title">管理端登录</h1>
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model.trim="form.username"
            autocomplete="username"
            placeholder="请输入用户名"
            size="large"
          />
        </el-form-item>

        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            autocomplete="current-password"
            placeholder="请输入密码"
            show-password
            size="large"
            type="password"
          />
        </el-form-item>

        <el-alert v-if="errorMessage" :closable="false" :title="errorMessage" show-icon type="error" />

        <el-button
          class="login-submit"
          :loading="isSubmitting"
          native-type="submit"
          size="large"
          type="primary"
        >
          登录
        </el-button>
      </el-form>
    </section>
  </main>
</template>

<script setup lang="ts">
import type { FormInstance, FormRules } from "element-plus";
import { reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { adminLogin, getErrorMessage, setAdminSessionToken } from "../../api/client";

const route = useRoute();
const router = useRouter();

const formRef = ref<FormInstance>();
const isSubmitting = ref(false);
const errorMessage = ref("");
const form = reactive({
  password: "",
  username: "",
});
const rules: FormRules<typeof form> = {
  password: [{ message: "请输入密码", required: true, trigger: "blur" }],
  username: [{ message: "请输入用户名", required: true, trigger: "blur" }],
};

function getRedirectPath(): string {
  const redirect = route.query.redirect;

  if (typeof redirect !== "string" || redirect.startsWith("/login") || redirect.startsWith("//")) {
    return "/";
  }

  return redirect.startsWith("/") ? redirect : "/";
}

async function handleLogin(): Promise<void> {
  if (isSubmitting.value) {
    return;
  }

  isSubmitting.value = true;
  errorMessage.value = "";

  try {
    const isValid = await formRef.value?.validate().catch(() => false);
    if (!isValid) {
      return;
    }

    const session = await adminLogin({
      password: form.password,
      username: form.username,
    });
    setAdminSessionToken(session.session_token);
    await router.replace(getRedirectPath());
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "登录失败，请检查用户名和密码");
  } finally {
    isSubmitting.value = false;
  }
}
</script>

<style scoped>
.login-page {
  display: grid;
  min-height: 100vh;
  place-items: center;
  padding: 24px;
  background: #f4f6f1;
}

.login-panel {
  width: min(100%, 420px);
  padding: 30px;
  background: #ffffff;
  border: 1px solid #dde5d9;
  border-radius: 8px;
  box-shadow: 0 22px 60px rgb(10 27 17 / 22%);
}

.login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 28px;
}

.login-brand-mark {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  background: #173c2d;
  border-radius: 6px;
  color: #ffffff;
  font-size: 14px;
  font-weight: 800;
}

.login-brand-title {
  color: #17251d;
  font-size: 16px;
  font-weight: 800;
  line-height: 1.2;
}

.login-brand-subtitle {
  margin-top: 6px;
  color: #667166;
  font-size: 13px;
}

.login-form {
  display: grid;
  gap: 4px;
}

.login-title {
  margin: 0 0 10px;
  color: #17251d;
  font-size: 22px;
  font-weight: 800;
  letter-spacing: 0;
}

.login-submit {
  width: 100%;
  margin-top: 18px;
}
</style>
