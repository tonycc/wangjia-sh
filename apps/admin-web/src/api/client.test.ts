import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiRequest,
  clearTokens,
  getAccessToken,
  setOnUnauthorized,
  setTokens,
  testAdminAiProviderGenerationConfig,
} from "./client";

describe("api client unauthorized handling", () => {
  beforeEach(() => {
    clearTokens();
  });

  afterEach(() => {
    setOnUnauthorized(() => {});
    vi.unstubAllGlobals();
    clearTokens();
  });

  it("does not clear a newer session when an older authenticated request returns 401", async () => {
    let resolveResponse!: (response: Response) => void;
    const pendingResponse = new Promise<Response>((resolve) => {
      resolveResponse = resolve;
    });
    const onUnauthorized = vi.fn();
    setOnUnauthorized(onUnauthorized);
    setTokens("expired-access-token", "expired-refresh-token");
    vi.stubGlobal("fetch", vi.fn(() => pendingResponse));

    const request = apiRequest({ method: "GET", path: "/api/v1/identity/me" });
    setTokens("new-access-token", "new-refresh-token");
    resolveResponse(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 }));

    await expect(request).rejects.toMatchObject({ statusCode: 401 });
    expect(getAccessToken()).toBe("new-access-token");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("clears the active session when its own authenticated request returns 401", async () => {
    const onUnauthorized = vi.fn(clearTokens);
    setOnUnauthorized(onUnauthorized);
    setTokens("active-access-token", "active-refresh-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 }))),
    );

    await expect(apiRequest({ method: "GET", path: "/api/v1/identity/me" })).rejects.toMatchObject({
      statusCode: 401,
    });
    expect(onUnauthorized).toHaveBeenCalledOnce();
    expect(getAccessToken()).toBeNull();
  });
});

describe("admin AI provider probes", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("calls the real-generation probe endpoint", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(new Response(JSON.stringify({
      provider: "wanxiang",
      success: true,
      message: "实际生成成功",
    }), { status: 200 })));
    vi.stubGlobal("fetch", fetchMock);

    await testAdminAiProviderGenerationConfig();

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/admin/config/ai-providers/test-generation",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
