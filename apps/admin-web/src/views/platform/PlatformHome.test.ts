import { createPinia, setActivePinia } from "pinia";
import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PlatformHome from "./PlatformHome.vue";
import { useIdentityStore } from "../../stores/identity";

const api = vi.hoisted(() => ({
  deleteTenantMember: vi.fn(),
  listManagedTenants: vi.fn(),
  listIdentityUsers: vi.fn(),
  listPlatformRoles: vi.fn(),
  listTenantMembers: vi.fn(),
  listTenantRoles: vi.fn(),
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
    deleteTenantMember: api.deleteTenantMember,
    listManagedTenants: api.listManagedTenants,
    listIdentityUsers: api.listIdentityUsers,
    listPlatformRoles: api.listPlatformRoles,
    listTenantMembers: api.listTenantMembers,
    listTenantRoles: api.listTenantRoles,
    resetIdentityUserPassword: api.resetIdentityUserPassword,
    updateIdentityUser: api.updateIdentityUser,
  };
});

function setPlatformPermissions(permissions: string[]) {
  const identity = useIdentityStore();
  identity.me = {
    identity_user_id: "platform-admin-1",
    subject_scope: "platform",
    email: "admin@example.com",
    phone: null,
    display_name: "平台管理员",
    client_id: "platform-admin-web",
    client_type: "web",
    tenant: null,
    membership: null,
    roles: ["platform-admin"],
    permissions,
    modules_enabled: [],
    session_id: "session-1",
    session_expires_at: "2026-12-08T00:00:00Z",
  };
}

describe("PlatformHome", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.restoreAllMocks();
    api.deleteTenantMember.mockReset();
    api.deleteTenantMember.mockResolvedValue(undefined);
    api.listTenantMembers.mockReset();
    api.listTenantMembers.mockResolvedValue({ members: [] });
    api.listTenantRoles.mockReset();
    api.listTenantRoles.mockResolvedValue({ roles: [] });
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

  it("removes a user from a tenant via the tenant members dialog after confirmation", async () => {
    setPlatformPermissions(["platform:membership:manage"]);
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.listTenantMembers
      .mockResolvedValueOnce({
        members: [{
          membership_id: "mem-1",
          identity_user_id: "user-1",
          email: "user@example.com",
          phone: "13800000009",
          display_name: "测试用户",
          status: "active",
          identity_status: "active",
          roles: ["tenant-admin"],
          headquarters: false,
          organization_id: null,
          organization_name: null,
          joined_at: "2026-12-01T00:00:00Z",
          last_login_at: null,
          mfa_enabled: false,
        }],
      })
      .mockResolvedValueOnce({ members: [] });
    api.listTenantRoles.mockResolvedValue({
      roles: [{
        id: "role-admin",
        code: "tenant-admin",
        name: "企业管理员",
        scope: "tenant",
        is_system: true,
        permissions: [],
      }],
    });

    const wrapper = mount(PlatformHome, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: {
            props: ["modelValue", "title"],
            template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>',
          },
        },
      },
    });
    await flushPromises();

    await wrapper.get('[data-action="platform-tenant-members"]').trigger("click");
    await flushPromises();
    expect(api.listTenantMembers).toHaveBeenCalledWith("tenant-1");
    expect(wrapper.text()).toContain("企业管理员");

    await wrapper.get('[data-action="platform-remove-tenant-member"]').trigger("click");
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalled();
    expect(api.deleteTenantMember).toHaveBeenCalledWith("tenant-1", "user-1");
    expect(wrapper.text()).toContain("已将「测试用户」移出租户「测试租户」");
  });

  it("removes a user from a tenant via the membership tag close button and respects cancel", async () => {
    setPlatformPermissions(["platform:membership:manage"]);
    api.listIdentityUsers.mockResolvedValue({
      users: [{
        id: "user-1",
        email: "user@example.com",
        phone: "13800000009",
        display_name: "测试用户",
        status: "active",
        platform_roles: [],
        memberships: [{
          membership_id: "mem-1",
          tenant_id: "tenant-1",
          tenant_name: "测试租户",
          status: "active",
          roles: ["tenant-admin"],
        }],
        last_login_at: null,
        mfa_enabled: false,
      }],
    });
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockRejectedValueOnce("cancel");

    const wrapper = mount(PlatformHome, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const closeBtn = wrapper.get('[data-action="platform-user-membership-tag"] .el-tag__close');
    await closeBtn.trigger("click");
    await flushPromises();
    expect(api.deleteTenantMember).not.toHaveBeenCalled();

    confirmSpy.mockResolvedValueOnce("confirm" as never);
    await closeBtn.trigger("click");
    await flushPromises();
    expect(api.deleteTenantMember).toHaveBeenCalledWith("tenant-1", "user-1");
    expect(wrapper.text()).toContain("已将「测试用户」移出租户「测试租户」");
  });

  it("hides tenant member removal controls without platform:membership:manage permission", async () => {
    setPlatformPermissions(["platform:tenant:manage"]);
    api.listIdentityUsers.mockResolvedValue({
      users: [{
        id: "user-1",
        email: "user@example.com",
        phone: "13800000009",
        display_name: "测试用户",
        status: "active",
        platform_roles: [],
        memberships: [{
          membership_id: "mem-1",
          tenant_id: "tenant-1",
          tenant_name: "测试租户",
          status: "active",
          roles: ["tenant-admin"],
        }],
        last_login_at: null,
        mfa_enabled: false,
      }],
    });

    const wrapper = mount(PlatformHome, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find('[data-action="platform-tenant-members"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="platform-user-membership-tag"] .el-tag__close').exists()).toBe(false);
  });
});
