import { effectScope, nextTick, shallowRef } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createModelLoader } from "./modelLoader";
import type { PlanFurnitureCatalogResponse } from "./types";
import { useModelUrls } from "./useModelUrls";

function catalog(version: string): PlanFurnitureCatalogResponse {
  return {
    items: [],
    assets_3d: ["bed", "sofa"].map((id) => ({
      id, code: id, name: id, semantic_category: id, space_group: "卧室",
      width_mm: 1800, depth_mm: 2000, height_mm: 900, model_glb_url: `https://storage.test/${id}?${version}`,
    })),
    url_expires_in_seconds: 900,
  };
}

function setup(valid: (url: string) => boolean, onRefresh?: () => void) {
  const current = shallowRef(catalog("v1"));
  const requestRefresh = vi.fn(onRefresh ?? (() => {
    void Promise.resolve().then(() => { current.value = catalog("v2"); });
  }));
  const download = vi.fn(async (url: string) => {
    if (!valid(url)) throw new Error("403");
    return url;
  });
  const scope = effectScope();
  const { modelUrl } = scope.run(() => useModelUrls(() => current.value, requestRefresh))!;
  return { scope, requestRefresh, download, load: createModelLoader(download, modelUrl) };
}

describe("模型下载", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("地址有效时直接下载，同一模型只下载一次", async () => {
    const { load, download, requestRefresh } = setup(() => true);
    await Promise.all([load("bed", ""), load("bed", "")]);
    expect(download.mock.calls).toEqual([["https://storage.test/bed?v1"]]);
    expect(requestRefresh).not.toHaveBeenCalled();
  });

  it("目录过期后先刷新一次再下载，已下载的模型不重复下载", async () => {
    const { load, download, requestRefresh } = setup(() => true);
    await load("bed", "");
    vi.advanceTimersByTime(900_000);
    await Promise.all([load("bed", ""), load("sofa", ""), load("sofa", "")]);
    expect(requestRefresh).toHaveBeenCalledTimes(1);
    expect(download.mock.calls.map(([url]) => url)).toEqual([
      "https://storage.test/bed?v1",
      "https://storage.test/sofa?v2",
    ]);
  });

  it("未到期却下载失败时刷新目录并重试，多个模型同时失败只刷新一次", async () => {
    const { load, requestRefresh } = setup((url) => url.endsWith("v2"));
    await expect(Promise.all([load("bed", ""), load("sofa", "")])).resolves.toEqual([
      "https://storage.test/bed?v2",
      "https://storage.test/sofa?v2",
    ]);
    expect(requestRefresh).toHaveBeenCalledTimes(1);
  });

  it("重试仍失败时交给调用方，短时间内再次失败不重复刷新目录", async () => {
    const { load, download, requestRefresh } = setup(() => false);
    await expect(load("bed", "")).rejects.toThrow("403");
    expect(download).toHaveBeenCalledTimes(2);
    await expect(load("bed", "")).rejects.toThrow("403");
    expect(requestRefresh).toHaveBeenCalledTimes(1);
  });

  it("目录一直没有更新时不会卡住", async () => {
    const { load, scope } = setup(() => true, () => {});
    vi.advanceTimersByTime(900_000);
    const waiting = load("bed", "");
    await nextTick();
    vi.advanceTimersByTime(10_000);
    await expect(waiting).resolves.toBe("https://storage.test/bed?v1");

    const closing = load("sofa", "");
    await nextTick();
    scope.stop();
    await expect(closing).resolves.toBe("https://storage.test/sofa?v1");
  });
});
