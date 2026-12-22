<template>
  <form class="login-form" @submit.prevent="submit">
    <div class="field">
      <input v-if="purpose === 'resume'" id="login-phone" :value="maskedPhone()" readonly aria-label="手机号" />
      <input v-else id="login-phone" v-model="phone" type="tel" inputmode="numeric" maxlength="11" autocomplete="tel" placeholder="手机号" aria-label="手机号" />
    </div>
    <div class="field">
      <input id="login-code" v-model="code" inputmode="numeric" maxlength="6" autocomplete="one-time-code" placeholder="验证码" aria-label="验证码" />
      <button type="button" class="link send" :disabled="left > 0 || sending" @click="requestCode">{{ left > 0 ? `${left} 秒后重发` : "获取验证码" }}</button>
    </div>
    <label v-if="purpose === 'login'" class="agree">
      <input id="login-agree" v-model="agreed" type="checkbox" />
      <span>同意<a href="#" class="link" @click.prevent="doc = '用户协议'">《用户协议》</a>和<a href="#" class="link" @click.prevent="doc = '隐私政策'">《隐私政策》</a></span>
    </label>
    <p class="error" role="alert">{{ error }}</p>
    <button class="btn wide" :class="purpose === 'close' ? 'danger' : 'primary'" :disabled="busy">{{ submitLabel }}</button>

    <Modal v-if="checking" title="拖动滑块完成验证" :width="360" @close="checking = false">
      <HumanCheck @pass="onPass" />
    </Modal>
    <Modal v-if="doc" :title="doc" @close="doc = ''"><p>正文待提供。</p></Modal>
  </form>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref } from "vue";
import { errorText } from "../app";
import { accountPhone, closeAccount, login, maskedPhone, sendCode } from "../server";
import Modal from "../ui/Modal.vue";
import HumanCheck from "./HumanCheck.vue";

const props = withDefaults(defineProps<{ /** resume：登录过期后用同一手机号继续，不再重复勾选协议。 */ purpose?: "login" | "close" | "resume"; submitLabel?: string }>(), { purpose: "login", submitLabel: "登录" });
const emit = defineEmits<{ done: [] }>();

const phone = ref(props.purpose === "resume" ? accountPhone() : "");
const code = ref("");
const agreed = ref(false);
const error = ref("");
const busy = ref(false);
const sending = ref(false);
const checking = ref(false);
const doc = ref("");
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
function requestCode() {
  if (ready()) checking.value = true;
}
async function onPass() {
  checking.value = false;
  sending.value = true;
  try {
    await sendCode(phone.value, props.purpose);
    sentTo = phone.value;
    left.value = 60;
    clearInterval(timer);
    timer = window.setInterval(() => { if ((left.value -= 1) <= 0) clearInterval(timer); }, 1000);
    document.getElementById("login-code")?.focus();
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
    await (props.purpose === "close" ? closeAccount(code.value) : login(phone.value, code.value));
    emit("done");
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
