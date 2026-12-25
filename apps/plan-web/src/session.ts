import { ref, shallowRef } from "vue";
import { ApiError, api, type User } from "./api/client";
import { clearCatalogCache } from "./editor/preload";

const HINT_KEY = "plan-web:signed-in";

/** 会话在 HttpOnly Cookie 中，页面读不到；这里只记上次是否登录过，避免首页或内页闪现。 */
function readHint(): boolean {
  try {
    return localStorage.getItem(HINT_KEY) === "1";
  } catch {
    return false;
  }
}
function writeHint(value: boolean) {
  try {
    if (value) localStorage.setItem(HINT_KEY, "1");
    else localStorage.removeItem(HINT_KEY);
  } catch {
    // 无痕模式等环境不能写入，不影响使用。
  }
}

/** checking 时上次登录过，正在确认会话是否仍有效。 */
export const status = ref<"checking" | "in" | "out">(readHint() ? "checking" : "out");
export const user = shallowRef<User | null>(null);
export const startupError = ref("");

export function signedIn(next: User) {
  user.value = next;
  status.value = "in";
  writeHint(true);
}
export function signedOut() {
  user.value = null;
  status.value = "out";
  writeHint(false);
  clearCatalogCache();
}

export async function checkSession() {
  startupError.value = "";
  try {
    signedIn(await api.me());
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) signedOut();
    // 从未登录过的人停在首页；登录过的人网络不好时不能当作已退出。
    else if (status.value === "checking") startupError.value = errorText(error);
  }
}

export async function logout() {
  await api.logout();
  signedOut();
}

/** 会话过期时在当前页弹出登录框，登录后重试一次；用户取消则返回 null。 */
export const relogin = shallowRef<{ title: string; done: (ok: boolean) => void } | null>(null);
let waiting: Promise<boolean> | null = null;

export function askLogin(title = "登录已过期，请重新登录"): Promise<boolean> {
  waiting ??= new Promise<boolean>((resolve) => {
    relogin.value = { title, done: resolve };
  }).finally(() => {
    relogin.value = null;
    waiting = null;
  });
  return waiting;
}

export async function withSession<T>(run: () => Promise<T>, title?: string): Promise<T | null> {
  try {
    return await run();
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) throw error;
    return (await askLogin(title)) ? run() : null;
  }
}

export const errorText = (error: unknown) => (error instanceof Error && error.message ? error.message : "出错了，请重试");
