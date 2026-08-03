import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiRequest,
  clearTokens,
  createAdminAiModel,
  deleteAdminAiModel,
  getAccessToken,
  listAdminAiModelPresets,
  listAdminAiModels,
  setOnUnauthorized,
  setOnTokensRefreshed,
  setAdminAiModelDefault,
  setTokens,
  testAdminAiModelConnection,
  testAdminAiModelGeneration,
  updateAdminAiModel,
} from "./client";

describe("api client unauthorized handling", () => {
  beforeEach(() => {
    clearTokens();
  });

  afterEach(() => {
    setOnUnauthorized(() => {});
    setOnTokensRefreshed(() => {});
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

  it("refreshes an expired access token and retries the original request", async () => {
    const refreshed = {
      access_token: "refreshed-access-token",
      refresh_token: "refreshed-refresh-token",
      expires_in: 900,
      subject: {
        identity_user_id: "user-1",
        tenant_id: "tenant-1",
        membership_id: "membership-1",
        subject_scope: "tenant",
        client_id: "supply-web",
        roles: ["ops-admin"],
        permissions: ["admin:read"],
      },
    };
    setTokens("expired-access-token", "active-refresh-token");
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Unauthorized" }), { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(refreshed), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(apiRequest<{ ok: boolean }>({ method: "GET", path: "/api/v1/identity/me" })).resolves.toEqual({ ok: true });
    expect(getAccessToken()).toBe("refreshed-access-token");
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[2][1]).toEqual(expect.objectContaining({
      headers: expect.objectContaining({ Authorization: "Bearer refreshed-access-token" }),
    }));
  });
});

describe("admin AI model client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("calls AI model CRUD and state endpoints", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(new Response(JSON.stringify({ id: "m1", success: true }), { status: 200 })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listAdminAiModelPresets();
    await listAdminAiModels();
    await createAdminAiModel({
      name: "Test Model",
      provider_preset: "wanxiang",
      protocol: "ali_multimodal",
      endpoint_mode: "base_url",
      endpoint: "https://api.example.com/v1",
      model_id: "gpt-image-2",
      api_key: "test-key",
      parameters: {},
    });
    await updateAdminAiModel("m1", { name: "Updated", clear_api_key: false });
    await testAdminAiModelConnection("m1");
    await testAdminAiModelGeneration("m1");
    await setAdminAiModelDefault("m1");
    await deleteAdminAiModel("m1");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/admin/ai-models/m1/set-default",
      expect.objectContaining({ method: "POST" }),
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/admin/ai-models/m1/test-generation",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
