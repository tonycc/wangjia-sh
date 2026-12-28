<template>
  <main class="site" :class="{ 'has-rail': showRail }">
    <HomePage v-if="status === 'out'" />
    <p v-else-if="startupError" class="failed">{{ startupError }} <button class="link" @click="checkSession">重试</button></p>
    <p v-else-if="status === 'in' && failedPath" class="failed">页面加载失败 <button class="link" @click="reload">重新加载</button></p>
    <template v-else-if="status === 'in'">
      <SiteHeader v-if="showRail" />
      <div class="site-content">
        <RouterView />
      </div>
    </template>
  </main>

  <Modal v-if="dialog" :title="dialog.title" :closable="false" :width="400" @close="dialog.resolve(null)">
    <p v-if="dialog.text" class="dialog-text">{{ dialog.text }}</p>
    <div class="dialog-actions">
      <button v-for="choice in dialog.choices" :key="choice.value" class="btn" :class="choice.tone" @click="dialog.resolve(choice.value)">{{ choice.label }}</button>
      <button class="btn" @click="dialog.resolve(null)">取消</button>
    </div>
  </Modal>
  <Modal v-if="relogin" :title="relogin.title" @close="relogin.done(false)">
    <LoginForm submit-label="登录并继续" @done="onRelogin" />
  </Modal>
  <Transition name="toast">
    <div v-if="toast" class="toast" :class="toast.tone" role="status">
      {{ toast.text }}
      <button v-if="toast.action" @click="toast.action.run()">{{ toast.action.label }}</button>
    </div>
  </Transition>
</template>

<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { RouterView, useRoute, useRouter } from "vue-router";
import type { User } from "./api/client";
import { dialog, toast } from "./feedback";
import HomePage from "./pages/HomePage.vue";
import LoginForm from "./pages/LoginForm.vue";
import SiteHeader from "./pages/SiteHeader.vue";
import { failedPath } from "./router";
import { checkSession, relogin, signedIn, startupError, status } from "./session";
import Modal from "./ui/Modal.vue";

const route = useRoute();
const router = useRouter();
const showRail = computed(() => status.value === "in" && !failedPath.value && !route.meta.bare);

/** 重新请求整个页面，才能取到新版本的脚本。 */
const reload = () => location.assign(failedPath.value);

function onRelogin(next: User | null) {
  if (next) signedIn(next);
  relogin.value?.done(true);
}
// 首次解析地址前 route.path 也是「/」，要等路由就绪再判断，否则刷新内页会被带走。
void router.isReady().then(() => {
  watch([status, () => route.path], ([current, path]) => {
    if (current === "in" && path === "/") router.replace("/plans").catch(() => undefined);
  }, { immediate: true });
});
onMounted(checkSession);
</script>

<style>
#app { display: flex; flex-direction: column; }
.site { position: relative; display: flex; flex: 1; flex-direction: column; min-height: 0; overflow: auto; }
.site.has-rail { flex-direction: row; overflow: hidden; }
.site-content { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; overflow: auto; }
.site > .failed { margin: auto; }
.dialog-text { margin-bottom: 20px; }
.dialog-actions { display: flex; flex-direction: column; gap: 10px; }
.toast { position: fixed; left: 50%; bottom: calc(88px + env(safe-area-inset-bottom)); z-index: 60; display: flex; align-items: center; gap: 14px; max-width: calc(100% - 32px); padding: 11px 18px; border-radius: 11px; background: var(--ink); color: #fff; font-size: 14px; transform: translateX(-50%); box-shadow: 0 10px 30px rgba(44, 38, 32, 0.28); }
.toast.error { background: var(--danger); }
.toast button { flex: none; color: #ffc9ac; font-weight: 600; }
.toast-enter-active, .toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translate(-50%, 8px); }

@media (max-width: 767px) {
  .site.has-rail { flex-direction: column; }
}
</style>
