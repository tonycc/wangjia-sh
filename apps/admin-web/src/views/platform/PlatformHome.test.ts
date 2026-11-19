import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PlatformHome from "./PlatformHome.vue";

const api = vi.hoisted(() => ({
  listManagedTenants: vi.fn(),
  listIdentityUsers: vi.fn(),
  listPlatformRoles: vi.fn(),
  resetIdentityUserPassword: vi.fn(),
  updateIdentityUser: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRouter: () => ({ replace: vi.fn() }),
}));

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return {
    ...original,
    listManagedTenants: api.listManagedTenants,
    listIdentityUsers: api.listIdentityUsers,
    listPlatformRoles: api.listPlatformRoles,
    resetIdentityUserPassword: api.resetIdentityUserPassword,
    updateIdentityUser: api.updateIdentityUser,
  };
});

describe("PlatformHome", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    api.resetIdentityUserPassword.mockReset();
    api.resetIdentityUserPassword.mockResolvedValue(undefined);
    api.updateIdentityUser.mockReset();
    api.updateIdentityUser.mockResolvedValue(undefined);
    api.listManagedTenants.mockResolvedValue({
      tenants: [{
        id: "tenant-1",
        code: "tenant-1",
        name: "测试租户",
        status: "active",
        description: null,
        modules_enabled: ["project", "supplier", "material"],
      }],
    });
    api.listIdentityUsers.mockResolvedValue({
      users: [{
        id: "user-1",
        email: "user@example.com",
        phone: "13800000009",
        display_name: "测试用户",
        status: "active",
        platform_roles: ["platform-admin"],
        memberships: [],
        last_login_at: null,
        mfa_enabled: false,
      }],
    });
    api.listPlatformRoles.mockResolvedValue({ roles: [] });
  });

  it("loads the operational platform management console", async () => {
    const wrapper = mount(PlatformHome, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("租户与模块授权");
    expect(wrapper.text()).toContain("统一身份与平台角色");
    expect(wrapper.text()).toContain("测试租户");
    expect(wrapper.text()).toContain("测试用户");
    expect(wrapper.text()).toContain("登录账号");
    expect(wrapper.text()).toContain("user@example.com / 13800000009");
    expect(wrapper.text()).not.toContain("平台控制台建设中");
  });

  it("resets a platform user's password after confirmation", async () => {
    const wrapper = mount(PlatformHome, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: { template: '<div><slot /><slot name="footer" /></div>' },
        },
      },
    });
    await flushPromises();

    await wrapper.get('[data-action="platform-reset-user-password"]').trigger("click");
    await wrapper.get('input[data-action="platform-reset-password-input"]').setValue("new-password-123");
    await wrapper.get('input[data-action="platform-reset-password-confirmation"]').setValue("different");
    await wrapper.get('[data-action="submit-platform-password-reset"]').trigger("click");
    expect(api.resetIdentityUserPassword).not.toHaveBeenCalled();

    await wrapper.get('input[data-action="platform-reset-password-confirmation"]').setValue("new-password-123");
    await wrapper.get('[data-action="submit-platform-password-reset"]').trigger("click");
    await flushPromises();
    expect(api.resetIdentityUserPassword).toHaveBeenCalledWith("user-1", "new-password-123");
    expect(wrapper.text()).toContain("现有会话已退出");
  });

  it("edits a shared identity's login details", async () => {
    const wrapper = mount(PlatformHome, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: { template: '<div><slot /><slot name="footer" /></div>' },
        },
      },
    });
    await flushPromises();

    await wrapper.get('[data-action="platform-edit-user"]').trigger("click");
    await wrapper.get('input[data-action="platform-edit-display-name"]').setValue("新姓名");
    await wrapper.get('input[data-action="platform-edit-email"]').setValue("");
    await wrapper.get('[data-action="submit-platform-edit-user"]').trigger("click");
    await flushPromises();

    expect(api.updateIdentityUser).toHaveBeenCalledWith("user-1", {
      email: null,
      phone: "13800000009",
      display_name: "新姓名",
    });
  });
});
