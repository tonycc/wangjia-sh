<template>
  <div class="root">
    <ProtoBar v-if="!framed" :phone="phoneFrame" @toggle="togglePhone" />
    <div v-if="phoneFrame && !framed" class="stage">
      <iframe ref="frame" :src="frameSrc" title="手机预览" />
    </div>
    <main v-else class="site">
      <HomePage v-if="!signedIn" />
      <EditorPage v-else-if="editing" :key="editorKey" :plan-id="editing.planId" :id="editing.id" @saved="onSaved" />
      <template v-else>
        <SiteHeader />
        <FindPage v-if="route.startsWith('/find')" />
        <PlansPage v-else />
      </template>
    </main>

    <Modal v-if="dialog" :title="dialog.title" :closable="false" :width="400" @close="dialog.resolve(null)">
      <p v-if="dialog.text" class="dialog-text">{{ dialog.text }}</p>
      <div class="dialog-actions">
        <button v-for="choice in dialog.choices" :key="choice.value" class="btn" :class="choice.tone" @click="dialog.resolve(choice.value)">{{ choice.label }}</button>
        <button class="btn" @click="dialog.resolve(null)">取消</button>
      </div>
    </Modal>
    <Modal v-if="relogin" title="登录已过期，请重新登录" @close="relogin.done(false)">
      <LoginForm purpose="resume" submit-label="登录并继续" @done="relogin.done(true)" />
    </Modal>
    <Transition name="toast">
      <div v-if="toast" class="toast" :class="toast.tone" role="status">
        {{ toast.text }}
        <button v-if="toast.action" @click="toast.action.run()">{{ toast.action.label }}</button>
      </div>
    </Transition>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { dialog, go, guarded, relogin, resetRoute, route, signedIn, toast } from "./app";
import EditorPage from "./editor/EditorPage.vue";
import FindPage from "./pages/FindPage.vue";
import HomePage from "./pages/HomePage.vue";
import LoginForm from "./pages/LoginForm.vue";
import PlansPage from "./pages/PlansPage.vue";
import ProtoBar from "./ProtoBar.vue";
import SiteHeader from "./pages/SiteHeader.vue";
import { isSignedIn } from "./server";
import Modal from "./ui/Modal.vue";

const framed = new URLSearchParams(location.search).has("frame");
const phoneFrame = ref(false);
const frame = ref<HTMLIFrameElement | null>(null);
const frameSrc = computed(() => (phoneFrame.value ? `${location.href.split(/[?#]/)[0]}?frame=1${location.hash}` : ""));
/** 电脑和手机预览接着同一页操作；双击打开的本地文件之间只能用消息通信。 */
function togglePhone() {
  if (phoneFrame.value) frame.value?.contentWindow?.postMessage("close-phone", "*");
  else guarded(() => { phoneFrame.value = true; });
}
onMounted(() => window.addEventListener("message", (event) => {
  if (framed) {
    if (event.source === window.parent && event.data === "close-phone") guarded(() => window.parent.postMessage({ closed: location.hash }, "*"));
  } else if (event.source === frame.value?.contentWindow && typeof event.data?.closed === "string") {
    resetRoute(event.data.closed.slice(1) || "/plans");
    signedIn.value = isSignedIn();
    phoneFrame.value = false;
  }
}));

const editing = computed(() => {
  const [, page, id] = route.value.split("/");
  if (page === "new" && id) return { planId: id, id: undefined };
  if (page === "edit" && id) return { planId: undefined, id };
  return null;
});
/** 新方案首次保存后地址改为 /edit/:id，但不重新加载编辑器。 */
const editorKey = computed(() => route.value);
function onSaved(id: string) {
  go(`/edit/${id}`, { silent: true });
}
</script>

<style>
.root { display: flex; flex-direction: column; height: 100%; }
.site { position: relative; display: flex; flex: 1; flex-direction: column; min-height: 0; overflow: auto; }
.stage { flex: 1; min-height: 0; display: grid; place-items: center; padding: 16px; background: #ddd5c8; }
.stage iframe { width: 390px; height: min(844px, 100%); border: 0; border-radius: 28px; background: #fff; box-shadow: 0 0 0 9px #2c2620, 0 30px 60px rgba(44, 38, 32, 0.35); }
.dialog-text { margin-bottom: 20px; }
.dialog-actions { display: flex; flex-direction: column; gap: 10px; }
.toast { position: fixed; left: 50%; bottom: calc(88px + env(safe-area-inset-bottom)); z-index: 60; display: flex; align-items: center; gap: 14px; max-width: calc(100% - 32px); padding: 11px 18px; border-radius: 11px; background: var(--ink); color: #fff; font-size: 14px; transform: translateX(-50%); box-shadow: 0 10px 30px rgba(44, 38, 32, 0.28); }
.toast.error { background: var(--danger); }
.toast button { flex: none; color: #ffc9ac; font-weight: 600; }
.toast-enter-active, .toast-leave-active { transition: opacity 0.2s, transform 0.2s; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translate(-50%, 8px); }
</style>
