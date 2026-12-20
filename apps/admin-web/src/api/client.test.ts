import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiRequest,
  clearTokens,
  completeDesignAssetSourceUpload,
  createAdminAiModel,
  createDesignAssetSourceUploadIntent,
  deleteAdminAiModel,
  getAccessToken,
  getDesignAssetSemanticCategories,
  listAdminAiModelPresets,
  listAdminAiModels,
  retryDesignAssetDerivationJob,
  setOnUnauthorized,
  setOnTokensRefreshed,
  setAdminAiModelDefault,
  setTokens,
  testAdminAiModelConnection,
  testAdminAiModelGeneration,
  uploadDesignAssetSourceFile,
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

  describe("when a concurrent request already refreshed the token", () => {
    const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

    async function startLateRequest() {
      let respondLate!: (response: Response) => void;
      const late = new Promise<Response>((resolve) => {
        respondLate = resolve;
      });
      const onUnauthorized = vi.fn();
      setOnUnauthorized(onUnauthorized);
      setTokens("expired-access-token", "active-refresh-token");
      const fetchMock = vi.fn((url: string, init: RequestInit) => {
        const authorization = new Headers(init.headers).get("authorization");
        if (url.endsWith("/auth/refresh")) {
          return Promise.resolve(json(200, { access_token: "refreshed", refresh_token: "next-refresh" }));
        }
        if (authorization === "Bearer refreshed") return Promise.resolve(json(200, { ok: true }));
        return url.endsWith("/late") ? late : Promise.resolve(json(401, {}));
      });
      vi.stubGlobal("fetch", fetchMock);
      const request = apiRequest({ method: "GET", path: "/late" });
      await apiRequest({ method: "GET", path: "/first" });
      return { request, respondLate: () => respondLate(json(401, {})), fetchMock, onUnauthorized };
    }

    it("retries the late 401 with the new token without refreshing again", async () => {
      const { request, respondLate, fetchMock, onUnauthorized } = await startLateRequest();
      respondLate();

      await expect(request).resolves.toEqual({ ok: true });
      expect(fetchMock.mock.calls.filter(([url]) => url.endsWith("/auth/refresh"))).toHaveLength(1);
      expect(onUnauthorized).not.toHaveBeenCalled();
    });

    it.each([
      ["signed out", () => clearTokens()],
      ["switched account", () => setTokens("other-access", "other-refresh")],
    ])("does not retry after the user %s", async (_label, changeSession) => {
      const { request, respondLate, fetchMock } = await startLateRequest();
      changeSession();
      const calls = fetchMock.mock.calls.length;
      respondLate();

      await expect(request).rejects.toMatchObject({ statusCode: 401 });
      expect(fetchMock).toHaveBeenCalledTimes(calls);
    });
  });
});

describe("design asset direct source upload", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses the API for intent/completion and sends the file directly to the signed URL", async () => {
    const intent = {
      id: "intent-1",
      status: "pending" as const,
      upload_url: "https://cos.example.com/source-staging/intent-1.fbx?signature=test",
      object_path: "source-staging/intent-1.fbx",
      required_headers: {
        "Content-Type": "application/octet-stream",
        "x-amz-meta-upload-intent-id": "intent-1",
      },
      expires_at: "2026-08-14T12:00:00Z",
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(intent), { status: 201 }))
      .mockResolvedValueOnce(new Response(null, { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: "asset-1" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(["fbx"], "chair.fbx", { type: "application/octet-stream" });

    const createdIntent = await createDesignAssetSourceUploadIntent("asset-1", "version-1", {
      file_name: file.name,
      mime_type: "application/octet-stream",
      byte_size: file.size,
      idempotency_key: "source-upload-1",
    });
    await uploadDesignAssetSourceFile(createdIntent, file);
    await completeDesignAssetSourceUpload("asset-1", "version-1", createdIntent.id);

    expect(fetchMock.mock.calls[1]).toEqual([
      intent.upload_url,
      {
        method: "PUT",
        headers: intent.required_headers,
        body: file,
      },
    ]);
    expect(fetchMock.mock.calls[2][0]).toBe(
      "/api/v1/admin/design-assets/asset-1/versions/version-1/source-upload-completions",
    );
  });

  it("loads the versioned semantic category catalog", async () => {
    const catalog = {
      schema_version: "design-asset-semantic-categories-v1",
      categories: [{ code: "chair", label: "椅子" }],
    };
    const fetchMock = vi.fn(() =>
      Promise.resolve(new Response(JSON.stringify(catalog), { status: 200 })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(getDesignAssetSemanticCategories()).resolves.toEqual(catalog);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/admin/design-assets/semantic-categories",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("queues an explicit retry for the exact failed derivation job", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            id: "job-1",
            status: "queued",
            current_stage: "queued",
            retryable: false,
          }),
          { status: 200 },
        ),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await retryDesignAssetDerivationJob("asset/1", "version/1", "job/1");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/admin/design-assets/asset%2F1/versions/version%2F1/derivation-jobs/job%2F1/retry",
      expect.objectContaining({ method: "POST" }),
    );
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
