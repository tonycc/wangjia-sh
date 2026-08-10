import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PlatformHome from "./PlatformHome.vue";

const api = vi.hoisted(() => ({
  listManagedTenants: vi.fn(),
  listIdentityUsers: vi.fn(),
  listPlatformRoles: vi.fn(),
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
  };
});

describe("PlatformHome", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    api.listManagedTenants.mockResolvedValue({
      tenants: [{
        id: "tenant-1",
        code: "tenant-1",
        name: "测试租户",
        status: "active",
        description: null,
        modules_enabled: ["supply"],
      }],
    });
    api.listIdentityUsers.mockResolvedValue({
      users: [{
        id: "user-1",
        email: "user@example.com",
        username: "user-1",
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
    expect(wrapper.text()).not.toContain("平台控制台建设中");
  });
});
