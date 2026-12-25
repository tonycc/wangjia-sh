import { api, type FurnitureCatalog } from "../api/client";

export interface OpeningPreview {
  floorPlanId: string;
  name: string;
  spec: string;
  thumbnailUrl: string;
}

let editorLoaded = false;
let cached: { value: FurnitureCatalog; expiresAt: number } | null = null;
let inflight: Promise<FurnitureCatalog> | null = null;
let openingPreview: OpeningPreview | null = null;

/** 提前拉取编辑页脚本与样式块，点击进入时避免路由卡顿。 */
export function preloadEditor() {
  if (editorLoaded) return;
  editorLoaded = true;
  void import("../pages/EditorPage.vue").catch(() => {
    editorLoaded = false;
  });
}

export function getCachedCatalog(): FurnitureCatalog | null {
  if (!cached || Date.now() >= cached.expiresAt) return null;
  return cached.value;
}

/** 读取家具目录并按预签名有效期做短时内存缓存；refresh 时传 force=true。 */
export function loadFurnitureCatalog(force = false): Promise<FurnitureCatalog> {
  if (!force) {
    const hit = getCachedCatalog();
    if (hit) return Promise.resolve(hit);
    if (inflight) return inflight;
  }
  const request = api.furnitureCatalog().then((result) => {
    // 提前 60 秒过期，避免拿到临界失效的签名 URL。
    const ttlSeconds = Math.max(30, (result.url_expires_in_seconds || 900) - 60);
    cached = { value: result, expiresAt: Date.now() + ttlSeconds * 1000 };
    return result;
  }).finally(() => {
    if (inflight === request) inflight = null;
  });
  inflight = request;
  return request;
}

export function prefetchCatalog() {
  void loadFurnitureCatalog().catch(() => undefined);
}

export function clearCatalogCache() {
  cached = null;
  inflight = null;
}

export function setOpeningPreview(preview: OpeningPreview | null) {
  openingPreview = preview;
}

export function getOpeningPreview(floorPlanId?: string): OpeningPreview | null {
  if (!floorPlanId || !openingPreview || openingPreview.floorPlanId !== floorPlanId) return null;
  return openingPreview;
}
