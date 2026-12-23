<template>
  <form class="login-form" @submit.prevent="submit">
    <div class="field">
      <input id="login-phone" v-model="phone" type="tel" inputmode="numeric" maxlength="11" autocomplete="tel" placeholder="手机号" aria-label="手机号" />
    </div>
    <div class="field">
      <input id="login-code" ref="codeInput" v-model="code" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="验证码" aria-label="验证码" />
      <button type="button" class="link send" :disabled="left > 0 || sending" @click="requestCode">{{ left > 0 ? `${left} 秒后重发` : "获取验证码" }}</button>
    </div>
    <label v-if="purpose === 'login'" class="agree">
      <input id="login-agree" v-model="agreed" type="checkbox" />
      <span>同意<a href="#" class="link" @click.prevent="doc = 'terms'">《用户协议》</a>和<a href="#" class="link" @click.prevent="doc = 'privacy'">《隐私政策》</a></span>
    </label>
    <p class="error" role="alert">{{ error }}</p>
    <button class="btn wide" :class="purpose === 'close' ? 'danger' : 'primary'" :disabled="busy">{{ submitLabel }}</button>

    <LegalModal v-if="doc" :kind="doc" @close="doc = null" />
  </form>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { api, type User } from "../api/client";
import { passCaptcha } from "../api/captcha";
import { errorText } from "../session";
import LegalModal, { type LegalKind } from "./LegalModal.vue";

const props = withDefaults(defineProps<{ purpose?: "login" | "close"; submitLabel?: string }>(), { purpose: "login", submitLabel: "登录" });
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
let sentTo = "";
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
    const target = phone.value;
    const sent = await api.sendCode(target, props.purpose === "close" ? "delete_account" : "login", captcha);
    sentTo = target;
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
  if (sentTo !== phone.value) {
    error.value = "请先获取验证码";
    return;
  }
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
.login-form { display: grid; gap: 14px; }
.send { flex: none; padding: 8px 0 8px 12px; font-size: 14px; }
.agree { display: flex; align-items: center; gap: 8px; min-height: 28px; font-size: 14px; }
.agree input { width: 18px; height: 18px; accent-color: var(--brand); }
.error { margin: -6px 0; }
.btn { height: 48px; font-size: 16px; }
</style>
