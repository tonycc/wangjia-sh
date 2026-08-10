import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import UserManagement from "./UserManagement.vue";

const api = vi.hoisted(() => ({
  createTenantUser: vi.fn(),
  listTenantMembers: vi.fn(),
  listTenantRoles: vi.fn(),
  setMemberRoles: vi.fn(),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({
    tenantId: "tenant-1",
    hasPermission: () => true,
  }),
}));

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return { ...original, ...api };
});

function mountPage() {
  return mount(UserManagement, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        teleport: true,
        ElDialog: {
          template: "<div><slot /><slot name=\"footer\" /></div>",
        },
      },
    },
  });
}

describe("UserManagement", () => {
  beforeEach(() => {
    api.createTenantUser.mockReset();
    api.listTenantMembers.mockReset();
    api.listTenantRoles.mockReset();
    api.setMemberRoles.mockReset();
    api.listTenantRoles.mockResolvedValue({
      roles: [{
        id: "role-1",
        code: "tenant-admin",
        scope: "tenant",
        name: "租户管理员",
        is_system: true,
        tenant_id: null,
        description: "管理当前租户",
        permissions: [],
      }],
    });
    api.listTenantMembers.mockResolvedValue({
      members: [{
        membership_id: "membership-1",
        identity_user_id: "user-1",
        username: "zhangsan",
        display_name: "张三",
        email: "zhangsan@example.com",
        status: "active",
        roles: ["tenant-admin"],
        joined_at: "2026-08-06T10:00:00Z",
        last_login_at: null,
        mfa_enabled: false,
      }],
    });
    api.createTenantUser.mockResolvedValue({
      membership_id: "membership-2",
      identity_user_id: "user-2",
      username: "lisi",
      display_name: "李四",
      email: "lisi@example.com",
      status: "active",
      roles: [],
      joined_at: "2026-08-06T11:00:00Z",
      last_login_at: null,
      mfa_enabled: false,
    });
  });

  it("loads and renders the optimized user list", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(api.listTenantMembers).toHaveBeenCalledWith("tenant-1");
    expect(wrapper.find(".filter-panel").exists()).toBe(true);
    expect(wrapper.find(".data-table").exists()).toBe(true);
    expect(wrapper.text()).toContain("张三");
    expect(wrapper.text()).toContain("租户管理员");
    expect(wrapper.text()).toContain("当前显示 1 / 1 位用户");
  });

  it("creates a user in the current tenant", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[placeholder="name@example.com"]').setValue("lisi@example.com");
    await wrapper.get('input[placeholder="用于账号登录"]').setValue("lisi");
    await wrapper.get('input[placeholder="用户在系统内显示的名称"]').setValue("李四");
    await wrapper.get('input[placeholder="至少 8 个字符"]').setValue("password123");
    await wrapper.get('[data-action="submit-create-user"]').trigger("click");
    await flushPromises();

    expect(api.createTenantUser).toHaveBeenCalledWith("tenant-1", {
      email: "lisi@example.com",
      username: "lisi",
      display_name: "李四",
      password: "password123",
      role_ids: [],
    });
  });
});
