<template>
  <form class="login-form" @submit.prevent="submit">
    <div class="field input-box">
      <span class="prefix" aria-hidden="true">+86</span>
      <input id="login-phone" v-model="phone" type="tel" inputmode="numeric" maxlength="11" autocomplete="tel" placeholder="请输入手机号" aria-label="手机号" />
    </div>
    <div class="field input-box">
      <input id="login-code" ref="codeInput" v-model="code" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="请输入 6 位验证码" aria-label="验证码" />
      <button type="button" class="link send" :class="{ counting: left > 0 }" :disabled="left > 0 || sending" @click="requestCode">{{ left > 0 ? `${left}s 后重发` : "获取验证码" }}</button>
    </div>
    <label v-if="purpose === 'login'" class="agree">
      <input id="login-agree" v-model="agreed" type="checkbox" />
      <span>我已阅读并同意<a href="#" class="link" @click.prevent="doc = 'terms'">《用户协议》</a>和<a href="#" class="link" @click.prevent="doc = 'privacy'">《隐私政策》</a></span>
    </label>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <button class="btn wide submit-btn" :class="purpose === 'close' ? 'danger' : 'primary'" :disabled="busy">{{ submitLabel }}</button>

    <LegalModal v-if="doc" :kind="doc" @close="doc = null" />
  </form>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { api, type User } from "../api/client";
import { passCaptcha } from "../api/captcha";
import { errorText } from "../session";
import LegalModal, { type LegalKind } from "./LegalModal.vue";

const props = withDefaults(defineProps<{ purpose?: "login" | "close"; submitLabel?: string }>(), { purpose: "login", submitLabel: "登录 / 注册" });
/** 登录成功时带上用户；注销成功时为空。由使用方更新会话状态，以便先决定去哪一页。 */
const emit = defineEmits<{ done: [user: User | null] }>();

const phone = ref("");
const code = ref("");
const codeInput = ref<HTMLInputElement | null>(null);
const agreed = ref(false);
const error = ref("");
const busy = ref(false);
const sending = ref(false);
const doc = ref<LegalKind | null>(null);
const left = ref(0);
let timer = 0;

function ready(): boolean {
  error.value = !/^1[3-9]\d{9}$/.test(phone.value)
    ? "请输入 11 位手机号"
    : props.purpose === "login" && !agreed.value
      ? "请先同意用户协议和隐私政策"
      : "";
  return !error.value;
}
async function requestCode() {
  if (!ready()) return;
  sending.value = true;
  try {
    const captcha = await passCaptcha();
    if (!captcha) return;
    const sent = await api.sendCode(phone.value, props.purpose === "close" ? "delete_account" : "login", captcha);
    left.value = sent.resend_after_seconds;
    clearInterval(timer);
    timer = window.setInterval(() => { if ((left.value -= 1) <= 0) clearInterval(timer); }, 1000);
    codeInput.value?.focus();
  } catch (reason) {
    error.value = errorText(reason);
  } finally {
    sending.value = false;
  }
}
async function submit() {
  if (!ready()) return;
  if (!/^\d{6}$/.test(code.value)) {
    error.value = "请输入 6 位验证码";
    return;
  }
  busy.value = true;
  try {
    if (props.purpose === "close") {
      await api.deleteAccount(phone.value, code.value);
      emit("done", null);
    } else {
      emit("done", await api.login(phone.value, code.value));
    }
  } catch (reason) {
    error.value = errorText(reason);
  } finally {
    busy.value = false;
  }
}
onBeforeUnmount(() => clearInterval(timer));
</script>

<style scoped>
.login-form {
  display: grid;
  gap: 14px;
}
.input-box {
  height: 50px;
  padding: 0 16px;
  border-radius: 12px;
  background: #faf7f2;
  transition: background-color 0.15s, border-color 0.15s, box-shadow 0.15s;
}
.input-box:hover {
  border-color: var(--color-border-strong);
}
.input-box:focus-within {
  background: #fff;
}
.prefix {
  flex: none;
  margin-right: 12px;
  padding-right: 12px;
  border-right: 1px solid var(--line);
  color: var(--ink);
  font-size: 15px;
  font-weight: 550;
  line-height: 1;
}
.send {
  flex: none;
  margin-left: 10px;
  padding: 6px 0 6px 14px;
  border-left: 1px solid var(--line);
  font-size: 14px;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  white-space: nowrap;
}
.send.counting {
  color: var(--muted);
  opacity: 0.8;
}
.agree {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 2px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.5;
  cursor: pointer;
}
.agree input {
  flex: none;
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
  accent-color: var(--brand);
  cursor: pointer;
}
.agree .link {
  font-weight: 500;
}
.form-error {
  padding: 9px 12px;
  border-radius: 10px;
  background: #fdf2f2;
  color: var(--danger);
  font-size: 13px;
  line-height: 1.45;
}
.submit-btn {
  height: 50px;
  margin-top: 4px;
  border-radius: 12px;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 0.02em;
  transition: background-color 0.15s, border-color 0.15s, transform 0.12s, box-shadow 0.15s;
}
.submit-btn.primary {
  box-shadow: 0 6px 18px rgba(185, 87, 47, 0.24);
}
.submit-btn.primary:hover:not(:disabled) {
  box-shadow: 0 8px 22px rgba(156, 69, 34, 0.3);
  transform: translateY(-1px);
}
.submit-btn:active:not(:disabled) {
  transform: translateY(0);
}
</style>
