import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./client";

const reply = (status: number, body?: unknown) =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status })));
afterEach(() => vi.unstubAllGlobals());

describe("api", () => {
  it("shows the server's message and hides technical errors", async () => {
    reply(429, { detail: { code: "RATE_LIMITED", message: "操作太频繁，请稍后再试" } });
    await expect(api.areas()).rejects.toMatchObject({ status: 429, code: "RATE_LIMITED", message: "操作太频繁，请稍后再试" });
    reply(422, { detail: [{ loc: ["body"], msg: "Field required" }] });
    await expect(api.areas()).rejects.toMatchObject({ message: "服务暂不可用，请稍后重试" });
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(api.areas()).rejects.toMatchObject({ status: 0, message: "网络连接失败，请检查网络后重试" });
  });

  it("treats a missing preset layout as none, but not other failures", async () => {
    reply(404, { detail: { code: "LAYOUT_NOT_FOUND", message: "" } });
    await expect(api.layoutSeed("s")).resolves.toBeNull();
    reply(503, { detail: { code: "BUSY", message: "忙" } });
    await expect(api.layoutSeed("s")).rejects.toBeInstanceOf(ApiError);
  });

  it("leaves empty filters out of the query", async () => {
    reply(200, { items: [], total: 0 });
    const size = Object.getOwnPropertyDescriptor(URLSearchParams.prototype, "size");
    if (size) Object.defineProperty(URLSearchParams.prototype, "size", { get: () => undefined, configurable: true });
    await api.searchFloorPlans({ area_id: 1, keyword: "阳光", spec_type: null });
    if (size) Object.defineProperty(URLSearchParams.prototype, "size", size);
    // 较旧的浏览器没有 URLSearchParams.size，不能依赖它。
    const [url] = vi.mocked(fetch).mock.calls[0] as unknown as [string];
    expect(new URL(url, "http://x").searchParams.toString()).toBe(new URLSearchParams({ area_id: "1", keyword: "阳光" }).toString());
  });
});
