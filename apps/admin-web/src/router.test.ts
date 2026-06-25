import { beforeEach, describe, expect, it, vi } from "vitest";

const auth = {
  isAuthenticated: true,
  subject: null,
};
const identity = {
  hasPermission: vi.fn(() => false),
  loading: false,
  loadIdentity: vi.fn(),
  me: { identity_user_id: "tenant-user" },
  subjectScope: "tenant",
};

vi.mock("./stores/auth", () => ({
  useAuthStore: () => auth,
}));

vi.mock("./stores/identity", () => ({
  useIdentityStore: () => identity,
}));

import router from "./router";

describe("router permission fallback", () => {
  beforeEach(async () => {
    identity.hasPermission.mockClear();
    await router.replace("/login");
  });

  it("sends a tenant without admin permission to a non-admin supply page", async () => {
    await router.push("/supply/admin");

    expect(router.currentRoute.value.fullPath).toBe("/supply/sessions");
  });
});
