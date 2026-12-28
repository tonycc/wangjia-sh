import { reactive, ref, shallowRef } from "vue";
import { ApiError, isSignedIn } from "./server";

export const route = ref(readHash());
/** 地址栏显示的路径；新方案首次保存后与 route 不同。 */
let shown = route.value;
function readHash() {
  const boot = (window as unknown as { __PROTO_FRAME__?: { route?: string } }).__PROTO_FRAME__;
  return location.hash.replace(/^#/, "") || boot?.route || "/plans";
}

type Guard = (proceed: () => void) => boolean;
let guard: Guard | null = null;
/** 返回 false 时留在当前页，由页面稍后自行调用 proceed 离开。 */
export const setGuard = (next: Guard | null) => { guard = next; };
export function guarded(proceed: () => void) {
  if (!guard || guard(proceed)) proceed();
}

function writeHistory(path: string, replace: boolean) {
  const hash = `#${path}`;
  try {
    if (replace) history.replaceState(null, "", hash);
    else history.pushState(null, "", hash);
  } catch {
    // file:// 或沙箱预览环境下 history.pushState/replaceState 会抛 SecurityError，降级为纯 hash/内存路由。
    try {
      if (location.hash !== hash) location.hash = hash;
    } catch { /* 忽略受限环境 */ }
  }
}

export function go(path: string, options: { replace?: boolean; silent?: boolean } = {}) {
  if (options.silent) {
    writeHistory(path, true);
    shown = path;
    return;
  }
  if (path === shown) return;
  if (guard && !guard(() => go(path, options))) return;
  writeHistory(path, Boolean(options.replace));
  shown = path;
  route.value = path;
}
window.addEventListener("hashchange", sync);
window.addEventListener("popstate", sync);
function sync() {
  const next = readHash();
  if (next === shown) return;
  if (guard && !guard(() => go(next))) {
    writeHistory(shown, false);
    return;
  }
  shown = next;
  route.value = next;
}

/** 直接切到指定页，不询问当前页。 */
export function resetRoute(path: string) {
  writeHistory(path, true);
  shown = path;
  route.value = path;
}

export const signedIn = ref(isSignedIn());

export const toast = shallowRef<{ text: string; tone: "info" | "error"; action?: { label: string; run: () => void } } | null>(null);
let toastTimer = 0;
export function showToast(text: string, tone: "info" | "error" = "info", action?: { label: string; run: () => void }) {
  toast.value = { text, tone, action };
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => { toast.value = null; }, action ? 6000 : 3200);
}

export interface Choice<T extends string = string> {
  value: T;
  label: string;
  tone?: "primary" | "danger";
}
export const dialog = shallowRef<{ title: string; text?: string; choices: Choice[]; resolve: (value: string | null) => void } | null>(null);
export function ask<T extends string>(title: string, text: string | undefined, choices: Choice<T>[]): Promise<T | null> {
  dialog.value?.resolve(null);
  return new Promise((resolve) => {
    dialog.value = {
      title,
      text,
      choices,
      resolve: (value) => {
        dialog.value = null;
        resolve(value as T | null);
      },
    };
  });
}

/** 会话过期时在当前页弹出登录框，登录后重试一次；取消则返回 null，没有未保存内容的页面应转到登录页。 */
export const relogin = shallowRef<{ title: string; done: (ok: boolean) => void } | null>(null);
export async function withSession<T>(run: () => Promise<T>, title = "登录已过期，请重新登录"): Promise<T | null> {
  try {
    return await run();
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) throw error;
    const ok = await new Promise<boolean>((resolve) => { relogin.value = { title, done: resolve }; });
    relogin.value = null;
    return ok ? run() : null;
  }
}
export const errorText = (error: unknown) => (error instanceof Error ? error.message : "出错了，请重试");

export const screen = reactive({ width: window.innerWidth, height: window.innerHeight });
window.addEventListener("resize", () => Object.assign(screen, { width: window.innerWidth, height: window.innerHeight }));

export function timeText(time: number) {
  const date = new Date(time);
  const clock = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(time).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days === 0) return `今天 ${clock}`;
  if (days === 1) return `昨天 ${clock}`;
  return `${date.getMonth() + 1}月${date.getDate()}日`;
}
