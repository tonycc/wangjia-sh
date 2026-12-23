<template>
  <header class="head">
    <RouterLink to="/plans" class="home"><Brand /></RouterLink>
    <nav>
      <RouterLink v-for="[path, label] in LINKS" :key="path" :to="path" active-class="on">{{ label }}</RouterLink>
    </nav>
    <div class="account">
      <button class="who" :aria-expanded="open" aria-label="账号" @click.stop="open = !open"><Icon name="user" /><span>{{ phone }}</span></button>
      <div v-if="open" class="menu" role="menu">
        <p>{{ phone }}</p>
        <button role="menuitem" @click="leave">退出登录</button>
        <button role="menuitem" class="danger" @click="closing = true">注销账号</button>
      </div>
    </div>
    <Modal v-if="closing" title="注销账号" @close="closing = false">
      <p class="warn">{{ planCount === null ? "你的方案" : `你的 ${planCount} 份方案` }}会全部删除，不能恢复。</p>
      <LoginForm purpose="close" submit-label="删除方案并注销" @done="onClosed" />
    </Modal>
  </header>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink, useRouter } from "vue-router";
import { api } from "../api/client";
import { showToast } from "../feedback";
import { errorText, logout, signedOut, user } from "../session";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";
import Brand from "./Brand.vue";
import LoginForm from "./LoginForm.vue";

const LINKS = [["/plans", "我的方案"], ["/find", "找户型"]] as const;
const router = useRouter();
/** 在小程序换绑过手机号时，接口不返回号码。 */
const phone = computed(() => user.value?.phone ?? "我的账号");
const open = ref(false);
const closing = ref(false);
const planCount = ref<number | null>(null);

watch(closing, async (value) => {
  if (value) planCount.value = await api.listPlans().then(({ total }) => total, () => null);
});
async function leave() {
  try {
    await logout();
    await router.replace("/");
  } catch (error) {
    showToast(errorText(error), "error");
  }
}
function onClosed() {
  signedOut();
  void router.replace("/");
  showToast("账号已注销");
}
const hide = () => { open.value = false; };
onMounted(() => document.addEventListener("click", hide));
onBeforeUnmount(() => document.removeEventListener("click", hide));
</script>

<style scoped>
.head { position: sticky; top: 0; z-index: 10; display: flex; flex: none; align-items: center; gap: 40px; height: 64px; padding: 0 clamp(16px, 4vw, 56px); background: #fff; border-bottom: 1px solid var(--line); }
a { color: inherit; text-decoration: none; }
.home { color: var(--brand); }
nav { display: flex; gap: 28px; height: 100%; }
nav a { display: flex; align-items: center; height: 100%; border-bottom: 2.5px solid transparent; border-top: 2.5px solid transparent; font-weight: 550; white-space: nowrap; }
nav a:hover { color: var(--ink); }
nav a.on { border-bottom-color: var(--accent); color: var(--ink); }
.account { position: relative; margin-left: auto; }
.who { display: flex; align-items: center; gap: 7px; height: 44px; font-size: 14px; }
.menu { position: absolute; right: 0; top: 50px; width: 168px; padding: 6px; border: 1px solid var(--line); border-radius: 12px; background: #fff; box-shadow: 0 14px 34px rgba(44, 38, 32, 0.16); }
.menu p { display: none; padding: 8px 12px; color: var(--muted); font-size: 14px; }
.menu button { display: block; width: 100%; height: 40px; padding: 0 12px; border-radius: 8px; text-align: left; }
.menu button:hover { background: var(--paper); }
.menu .danger { color: var(--danger); }
.warn { margin-bottom: 16px; }
@media (max-width: 767px) {
  .head { gap: 18px; height: 54px; }
  .home :deep(.brand) { gap: 0; font-size: 0; }
  nav { gap: 20px; }
  .who span { display: none; }
  .who { width: 44px; justify-content: flex-end; }
  .menu p { display: block; }
}
</style>
