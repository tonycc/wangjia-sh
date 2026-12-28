<template>
  <div class="root">
    <ProtoBar v-if="!framed" :phone="phoneFrame" @toggle="togglePhone" />
    <div v-if="phoneFrame && !framed" class="stage">
      <iframe v-if="frameSrcDoc" ref="frame" :srcdoc="frameSrcDoc" title="手机预览" />
      <iframe v-else ref="frame" :src="frameSrc" title="手机预览" />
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
    <Modal v-if="relogin" :title="relogin.title" @close="relogin.done(false)">
      <LoginForm submit-label="登录并继续" @done="relogin.done(true)" />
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
import { exportStoreSnapshot, importStoreSnapshot, isSignedIn } from "./server";
import Modal from "./ui/Modal.vue";

const bootFrame = (window as unknown as { __PROTO_FRAME__?: { framed?: boolean } }).__PROTO_FRAME__;
const framed = Boolean(bootFrame?.framed) || new URLSearchParams(location.search).has("frame");
const phoneFrame = ref(false);
const frame = ref<HTMLIFrameElement | null>(null);
const frameSrcDoc = ref("");
const frameSrc = computed(() => (phoneFrame.value && !frameSrcDoc.value ? `${location.href.split(/[?#]/)[0]}?frame=1${location.hash}` : ""));

/** 单文件打包模式下用 srcdoc 构造隔离的 390px 手机视口，规避 file:// 或沙箱下 iframe 加载白屏。 */
function buildSingleFileSrcDoc(): string {
  const inlineScript = [...document.querySelectorAll('script[type="module"]')].find((s) => !s.getAttribute("src") && s.textContent?.trim());
  const inlineStyle = [...document.querySelectorAll("style")].map((s) => s.textContent ?? "").join("\n");
  if (!inlineScript?.textContent) return "";
  const closeScript = `${"<"}/script>`;
  const closeStyle = `${"<"}/style>`;
  const bootPayload = JSON.stringify({ framed: true, route: route.value, store: exportStoreSnapshot() }).replaceAll("</", "<\\/");
  const safeStyle = inlineStyle.replaceAll(`${"<"}/style`, `<\\/${"style"}`);
  const safeCode = inlineScript.textContent.replaceAll(`${"<"}/script`, `<\\/${"script"}`);
  return `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" /><title>手机预览</title><style>${safeStyle}${closeStyle}<script>window.__PROTO_FRAME__=${bootPayload};${closeScript}</head><body><div id="app"></div><script type="module">${safeCode}${closeScript}</body></html>`;
}

function togglePhone() {
  if (phoneFrame.value) {
    frame.value?.contentWindow?.postMessage("close-phone", "*");
    // 若 iframe 尚未响应，兜底直接切回桌面
    window.setTimeout(() => {
      if (phoneFrame.value) {
        phoneFrame.value = false;
        frameSrcDoc.value = "";
      }
    }, 300);
  } else {
    guarded(() => {
      frameSrcDoc.value = buildSingleFileSrcDoc();
      phoneFrame.value = true;
    });
  }
}
onMounted(() => window.addEventListener("message", (event) => {
  if (framed) {
    if (event.source === window.parent && event.data === "close-phone") {
      guarded(() => window.parent.postMessage({ closed: route.value, store: exportStoreSnapshot() }, "*"));
    }
  } else if (event.source === frame.value?.contentWindow && typeof event.data?.closed === "string") {
    if (typeof event.data.store === "string") importStoreSnapshot(event.data.store);
    resetRoute(event.data.closed || "/plans");
    signedIn.value = isSignedIn();
    phoneFrame.value = false;
    frameSrcDoc.value = "";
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
