import { beforeEach, describe, expect, it, vi } from "vitest";

const auth = {
  isAuthenticated: true,
  subject: null,
};
const identity = {
  hasPermission: vi.fn<(permission: string) => boolean>(() => false),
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
    identity.subjectScope = "tenant";
    await router.replace("/login");
  });

  it("lets every tenant role open the overview", async () => {
    await router.push("/supply/admin");

    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");
    expect(router.currentRoute.value.meta.title).toBe("概览");
  });

  it("sends a brand party without a page permission back to the overview", async () => {
    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "material:own:write" || permission === "material:read",
    );

    await router.push("/supply/projects");

    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");
  });

  it("exposes the project product library route for project readers", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "project:read");

    await router.push("/supply/projects/project-001/products");

    expect(router.currentRoute.value.meta.title).toBe("项目产品库");
  });

  it("does not treat quantity read as project read", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "quantity:read");

    await router.push("/supply/projects");

    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");
  });

  it("keeps the operations overview available with the dashboard permission", async () => {
    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "analytics:dashboard:read",
    );

    await router.push("/supply/admin");

    expect(router.currentRoute.value.meta.title).toBe("概览");
  });

  it("uses the renamed tenant user management route", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "tenant:member:manage");

    await router.push("/supply/users");

    expect(router.currentRoute.value.meta.title).toBe("用户管理");
  });

  it("exposes the support inbox only to operators who can reply", async () => {
    identity.hasPermission.mockImplementation(() => false);
    await router.push("/supply/admin/support");
    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");

    identity.hasPermission.mockImplementation((permission: string) => permission === "support:reply");
    await router.push("/supply/admin/support/ticket-1");
    expect(router.currentRoute.value.meta.title).toBe("工单详情");
  });

  it("exposes plan layout editing to ops writers", async () => {
    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "ops:plan_layout:write",
    );

    await router.push("/supply/admin/plan-layouts");
    expect(router.currentRoute.value.meta.title).toBe("户型布局");

    await router.push("/supply/admin/plan-layouts/confirm");
    expect(router.currentRoute.value.meta.title).toBe("确认户型");

    await router.push("/supply/admin/plan-layouts/edit");
    expect(router.currentRoute.value.meta.title).toBe("编辑布局");
  });

  it("exposes the permission catalog to tenant role managers", async () => {
    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "tenant:role:manage",
    );

    await router.push("/supply/permissions");

    expect(router.currentRoute.value.meta.title).toBe("权限目录");
  });

  it("exposes the platform permission catalog to platform administrators", async () => {
    identity.subjectScope = "platform";
    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "platform:user:manage",
    );

    await router.push("/platform/permissions");

    expect(router.currentRoute.value.meta.title).toBe("权限目录");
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

    it("returns to sync records when entered from sync records", async () => {
      await router.push("/supply/quantities/quantity-sheet-001?from=sync-records");
      const back = resolveBack();
      expect(back.label).toBe("返回同步记录");
      expect(back.to).toBe("/supply/quantities/sync-records");
    });

    it("returns to the originating project from both detail pages", async () => {
      for (const path of ["/supply/quantities/sheet-1", "/supply/quantities/sync-records/record-1"]) {
        await router.push(`${path}?from=project&projectId=project-1`);
        expect(resolveBack()).toEqual({ label: "返回项目详情", to: "/supply/projects/project-1" });
      }
      await router.push("/supply/quantities/sheet-1?from=project");
      expect(resolveBack().to).toBe("/supply/quantities");
    });

    it("exposes the sync records list route", async () => {
      await router.push("/supply/quantities/sync-records");
      expect(router.currentRoute.value.meta.title).toBe("同步记录");
    });
  });
});
