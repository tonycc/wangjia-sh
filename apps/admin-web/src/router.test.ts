import { beforeEach, describe, expect, it, vi } from "vitest";

const auth = {
  isAuthenticated: true,
  subject: null,
};
const identity = {
  hasModule: vi.fn<(module: string) => boolean>(() => true),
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
    auth.isAuthenticated = true;
    auth.subject = null;
    identity.hasModule.mockReset();
    identity.hasModule.mockReturnValue(true);
    identity.hasPermission.mockClear();
    identity.subjectScope = "tenant";
    await router.replace("/login");
  });

  it("starts at role selection and opens a role login page", async () => {
    auth.isAuthenticated = false;
    await router.push("/login");
    expect(router.currentRoute.value.name).toBe("login-home");

    await router.push("/login/project-ops");
    expect(router.currentRoute.value.meta.clientId).toBe("supply-web");
    expect(router.currentRoute.value.meta.loginRole).toBe("项目运营");

    await router.push("/platform/login?redirect=/platform");
    expect(router.currentRoute.value.path).toBe("/login/platform");
    expect(router.currentRoute.value.meta.clientId).toBe("platform-admin-web");
    expect(router.currentRoute.value.query.redirect).toBe("/platform");
  });

  it("lets every tenant role open the overview", async () => {
    await router.push("/supply/admin");

    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");
    expect(router.currentRoute.value.meta.title).toBe("概览");
  });

  it("uses the menu name for project, supplier, and support pages", async () => {
    identity.hasPermission.mockImplementation(
      (permission: string) =>
        permission === "project:read" || permission === "brand_party:manage" || permission === "support:reply",
    );

    await router.push("/supply/projects");
    expect(router.currentRoute.value.meta.navigationKey).toBe("item:/supply/projects");

    await router.push("/supply/brand-parties/product");
    expect(router.currentRoute.value.meta.navigationKey).toBe("item:/supply/brand-parties/product");

    await router.push("/supply/brand-parties/design");
    expect(router.currentRoute.value.meta.navigationKey).toBe("item:/supply/brand-parties/design");

    await router.push("/supply/admin/support");
    expect(router.currentRoute.value.meta.navigationKey).toBe("item:/supply/admin/support");
  });

  it("lets a supplier open the product list with the own-catalog permission", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "material:own:write");

    await router.push("/supply/materials/products");

    expect(router.currentRoute.value.meta.title).toBe("产品管理");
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

  it("returns to the company list from the header after a company is opened", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "project:read");

    await router.push("/supply/projects");
    const backTo = router.currentRoute.value.meta.backTo as {
      label: string;
      to: string;
      show: (current: { query?: Record<string, unknown> }) => boolean;
    };
    expect(backTo.label).toBe("返回公司列表");
    expect(backTo.to).toBe("/supply/projects");
    expect(backTo.show(router.currentRoute.value)).toBe(false);

    await router.push("/supply/projects?company=branch-1");
    expect(backTo.show(router.currentRoute.value)).toBe(true);
  });

  it("returns from a project to the selected company", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "project:read");

    await router.push("/supply/projects/project-001?company=branch-1");
    const route = router.currentRoute.value;
    const backTo = route.meta.backTo as {
      label: string;
      to: (current: typeof route) => { path: string; query: { company: string } };
    };

    expect(backTo.label).toBe("返回项目列表");
    expect(backTo.to(route)).toEqual({ path: "/supply/projects", query: { company: "branch-1" } });
  });

  it("does not treat quantity read as project read", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "quantity:read");

    await router.push("/supply/projects");

    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");
  });

  it("keeps the operations overview available with the dashboard permission", async () => {
    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "overview:read",
    );

    await router.push("/supply/admin");

    expect(router.currentRoute.value.meta.title).toBe("概览");
  });

  it("exposes navigation names only to the menu permission", async () => {
    identity.hasPermission.mockImplementation(() => false);
    await router.push("/supply/settings/navigation");
    expect(router.currentRoute.value.fullPath).toBe("/supply/admin");

    identity.hasPermission.mockImplementation(
      (permission: string) => permission === "tenant:navigation:manage",
    );
    await router.push("/supply/settings/navigation");
    expect(router.currentRoute.value.meta.title).toBe("菜单名称");
  });

  it("uses the renamed tenant user management route", async () => {
    identity.hasPermission.mockImplementation((permission: string) => permission === "tenant:user:manage");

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
      (permission: string) => permission === "tenant:permission:read",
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
      identity.hasPermission.mockImplementation(
        (permission: string) => permission === "quantity:read" || permission === "quantity:sync:read",
      );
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

    it("keeps the selected company when returning to the originating project", async () => {
      await router.push("/supply/quantities/sheet-1?from=project&projectId=project-1&company=branch-1");
      expect(resolveBack()).toEqual({
        label: "返回项目详情",
        to: { path: "/supply/projects/project-1", query: { company: "branch-1" } },
      });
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
