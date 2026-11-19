import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, getIdentityMe: vi.fn() };
});

import {
  clearTokens,
  getIdentityMe,
  setTokens,
  type MeResponse,
} from "../api/client";
import { useAuthStore } from "./auth";
import { useIdentityStore } from "./identity";

const currentIdentity: MeResponse = {
  identity_user_id: "new-user",
  email: "new-user@example.com",
  phone: null,
  display_name: "新用户",
  subject_scope: "tenant",
  tenant: { id: "tenant-1", name: "默认租户", code: "default" },
  membership: { id: "membership-1", joined_at: "2026-06-24T00:00:00Z" },
  client_id: "supply-web",
  client_type: "web",
  roles: ["ops-admin"],
  permissions: ["admin:read"],
  modules_enabled: ["project", "supplier", "material"],
  session_id: "new-session",
  session_expires_at: "2026-06-25T00:00:00Z",
};

describe("identity store", () => {
  beforeEach(() => {
    clearTokens();
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("keeps the newer identity when an older identity request fails", async () => {
    let rejectOlderRequest!: (error: Error) => void;
    const olderRequest = new Promise<MeResponse>((_resolve, reject) => {
      rejectOlderRequest = reject;
    });
    vi.mocked(getIdentityMe)
      .mockReturnValueOnce(olderRequest)
      .mockResolvedValueOnce(currentIdentity);
    setTokens("old-access-token", "old-refresh-token");
    useAuthStore();
    const identity = useIdentityStore();

    const olderLoad = identity.loadIdentity();
    setTokens("new-access-token", "new-refresh-token");
    await expect(identity.loadIdentity()).resolves.toEqual(currentIdentity);
    rejectOlderRequest(new Error("Unauthorized"));

    await expect(olderLoad).resolves.toBeNull();
    expect(identity.me).toEqual(currentIdentity);
  });
});
