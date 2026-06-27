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

  describe("quantity detail back target", () => {
    const resolveBack = () => {
      const route = router.currentRoute.value;
      const meta = route.meta.backTo as {
        label: (r: typeof route) => string;
        to: (r: typeof route) => string;
      };
      return { label: meta.label(route), to: meta.to(route) };
    };

    beforeEach(() => {
      identity.hasPermission.mockImplementation((permission: string) => permission === "quantity:read");
    });

    it("returns to version management when entered from versions", async () => {
      await router.push("/supply/quantities/quantity-sheet-001?from=versions");
      const back = resolveBack();
      expect(back.label).toBe("返回版本管理");
      expect(back.to).toBe("/supply/quantities/quantity-sheet-001/versions");
    });

    it("returns to the quantity list by default", async () => {
      await router.push("/supply/quantities/quantity-sheet-001");
      const back = resolveBack();
      expect(back.label).toBe("返回算量列表");
      expect(back.to).toBe("/supply/quantities");
    });
  });
});
