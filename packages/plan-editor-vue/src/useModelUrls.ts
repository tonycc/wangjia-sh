import { onScopeDispose, watch } from "vue";
import { catalogModelUrl } from "./planScene3d";
import type { PlanFurnitureCatalogResponse } from "./types";

/** 目录到达前已过去一段时间，下载也需要时间，因此提前一分钟视为失效。 */
const EXPIRY_MARGIN_MS = 60_000;
/** 使用方没有更新目录（例如请求失败）时，等待这么久后继续。 */
const REFRESH_TIMEOUT_MS = 10_000;
/** 模型文件本身有问题时，避免每次下载失败都重新请求目录。 */
const FAILURE_REFRESH_INTERVAL_MS = 30_000;

/** 提供模型当前可用的下载地址；地址失效时请使用方刷新目录，并等待新目录到达。 */
export function useModelUrls(catalog: () => PlanFurnitureCatalogResponse, requestRefresh: () => void) {
  let receivedAt = Date.now();
  let failureRefreshAt = Number.NEGATIVE_INFINITY;
  let pending: { promise: Promise<void>; finish: () => void } | null = null;

  watch(
    catalog,
    () => {
      receivedAt = Date.now();
      pending?.finish();
    },
    { flush: "sync" },
  );
  onScopeDispose(() => pending?.finish());

  function expired(): boolean {
    const lifetime = catalog().url_expires_in_seconds * 1000;
    return Date.now() - receivedAt >= lifetime - Math.min(EXPIRY_MARGIN_MS, lifetime / 10);
  }

  function refresh(): Promise<void> {
    if (pending) return pending.promise;
    let resolve!: () => void;
    const promise = new Promise<void>((done) => {
      resolve = done;
    });
    const finish = () => {
      clearTimeout(timer);
      pending = null;
      resolve();
    };
    const timer = setTimeout(finish, REFRESH_TIMEOUT_MS);
    pending = { promise, finish };
    requestRefresh();
    return promise;
  }

  async function modelUrl(key: string, failedUrl?: string): Promise<string | undefined> {
    const current = catalogModelUrl(catalog(), key);
    if (failedUrl === undefined) {
      if (expired()) await refresh();
    } else if (current === undefined || current === failedUrl) {
      if (pending) {
        await pending.promise;
      } else if (Date.now() - failureRefreshAt >= FAILURE_REFRESH_INTERVAL_MS) {
        failureRefreshAt = Date.now();
        await refresh();
      }
    }
    return catalogModelUrl(catalog(), key);
  }

  function refreshIfExpired() {
    if (expired()) void refresh();
  }

  return { modelUrl, refreshIfExpired };
}
