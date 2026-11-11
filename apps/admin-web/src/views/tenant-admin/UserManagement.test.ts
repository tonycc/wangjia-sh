import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import UserManagement from "./UserManagement.vue";

const api = vi.hoisted(() => ({
  createTenantUser: vi.fn(),
  deleteTenantMember: vi.fn(),
  inviteExistingUser: vi.fn(),
  listTenantMembers: vi.fn(),
  listTenantRoles: vi.fn(),
  resetTenantMemberPassword: vi.fn(),
  updateTenantMember: vi.fn(),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({
    tenantId: "tenant-1",
    identityUserId: "user-1",
    hasPermission: () => true,
    hasAnyPermission: () => true,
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
    api.inviteExistingUser.mockReset();
    api.listTenantMembers.mockReset();
    api.listTenantRoles.mockReset();
    api.deleteTenantMember.mockReset();
    api.resetTenantMemberPassword.mockReset();
    api.updateTenantMember.mockReset();
    api.updateTenantMember.mockResolvedValue(undefined);
    api.listTenantRoles.mockResolvedValue({
      roles: [{
        id: "role-1",
        code: "tenant-admin",
        scope: "tenant",
        name: "企业管理员",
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
        phone: null,
        display_name: "张三",
        email: "zhangsan@example.com",
        status: "active",
        identity_status: "active",
        roles: ["tenant-admin"],
        joined_at: "2026-08-06T10:00:00Z",
        last_login_at: null,
        mfa_enabled: false,
      }],
    });
    api.createTenantUser.mockResolvedValue({
      membership_id: "membership-2",
      identity_user_id: "user-2",
      phone: null,
      display_name: "李四",
      email: "lisi@example.com",
      status: "active",
      identity_status: "active",
      roles: [],
      joined_at: "2026-08-06T11:00:00Z",
      last_login_at: null,
      mfa_enabled: false,
    });
    api.inviteExistingUser.mockResolvedValue({
      identity_user_id: "user-3",
      display_name: "已有用户",
      email: "existing@example.com",
    });
    api.resetTenantMemberPassword.mockResolvedValue(undefined);
  });

  it("loads and renders the optimized user list", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(api.listTenantMembers).toHaveBeenCalledWith("tenant-1");
    expect(wrapper.find(".filter-panel").exists()).toBe(true);
    expect(wrapper.find(".data-table").exists()).toBe(true);
    expect(wrapper.text()).toContain("张三");
    expect(wrapper.text()).toContain("企业管理员");
    expect(wrapper.text()).toContain("登录账号");
    const headers = wrapper.findAll(".el-table__header th").map((header) => header.text());
    expect(headers).toContain("登录账号");
    expect(headers).not.toContain("邮箱");
    expect(headers).not.toContain("手机号");
    expect(wrapper.text()).not.toContain("用户名");
    expect(wrapper.text()).toContain("当前显示 1 / 1 位用户");
    expect(wrapper.get('[data-action="edit-user"]').text()).toBe("编辑");
    expect(wrapper.get('[data-action="reset-user-password"]').text()).toBe("重置密码");
  });

  it("edits login identifiers, display name and roles together", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="edit-user"]').trigger("click");
    await wrapper.get('input[data-action="edit-display-name"]').setValue("新姓名");
    await wrapper.get('input[data-action="edit-email"]').setValue("");
    await wrapper.get('input[data-action="edit-phone"]').setValue("13800000008");
    await wrapper.get('[data-action="submit-edit-user"]').trigger("click");
    await flushPromises();

    expect(api.updateTenantMember).toHaveBeenCalledWith("tenant-1", "user-1", {
      email: null,
      phone: "13800000008",
      display_name: "新姓名",
      role_ids: ["role-1"],
    });
  });

  it("requires at least one login identifier when editing", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="edit-user"]').trigger("click");
    await wrapper.get('input[data-action="edit-email"]').setValue("");
    await wrapper.get('[data-action="submit-edit-user"]').trigger("click");
    expect(api.updateTenantMember).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("邮箱和手机号至少填写一项");
  });

  it("resets a member password only after confirmation matches", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="reset-user-password"]').trigger("click");
    await wrapper.get('input[data-action="reset-password-input"]').setValue("new-password-123");
    await wrapper.get('input[data-action="reset-password-confirmation"]').setValue("different-password");
    await wrapper.get('[data-action="submit-password-reset"]').trigger("click");
    expect(api.resetTenantMemberPassword).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("两次输入的密码不一致");

    await wrapper.get('input[data-action="reset-password-confirmation"]').setValue("new-password-123");
    await wrapper.get('[data-action="submit-password-reset"]').trigger("click");
    await flushPromises();

    expect(api.resetTenantMemberPassword).toHaveBeenCalledWith(
      "tenant-1", "user-1", "new-password-123",
    );
    expect(wrapper.text()).toContain("现有会话已退出");
  });

  it("creates a user in the current tenant", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[placeholder="name@example.com"]').setValue("lisi@example.com");
    await wrapper.get('input[placeholder="11 位手机号"]').setValue("13800000004");
    await wrapper.get('input[placeholder="用户在系统内显示的名称"]').setValue("李四");
    await wrapper.get('input[placeholder="至少 8 个字符"]').setValue("password123");
    await wrapper.get('[data-action="submit-create-user"]').trigger("click");
    await flushPromises();

    expect(api.createTenantUser).toHaveBeenCalledWith("tenant-1", {
      email: "lisi@example.com",
      phone: "13800000004",
      display_name: "李四",
      password: "password123",
      role_ids: [],
    });
  });

  it("invites an existing account without requesting a password", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.findAll('input[type="radio"]')[1].setValue();
    await wrapper.get('input[placeholder="邮箱或手机号"]').setValue("existing@example.com");
    expect(wrapper.find('input[data-action="create-password-input"]').exists()).toBe(false);
    await wrapper.get('[data-action="submit-create-user"]').trigger("click");
    await flushPromises();

    expect(api.inviteExistingUser).toHaveBeenCalledWith("tenant-1", {
      account: "existing@example.com", role_ids: [],
    });
    expect(api.createTenantUser).not.toHaveBeenCalled();
  });

  it("creates a phone-only user", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[placeholder="11 位手机号"]').setValue("13800000007");
    await wrapper.get('input[placeholder="至少 8 个字符"]').setValue("password123");
    await wrapper.get('[data-action="submit-create-user"]').trigger("click");
    await flushPromises();

    expect(api.createTenantUser).toHaveBeenCalledWith("tenant-1", {
      email: null, phone: "13800000007", display_name: null,
      password: "password123", role_ids: [],
    });
  });

  it("shows a disabled identity as unavailable even when membership is active", async () => {
    api.listTenantMembers.mockResolvedValueOnce({
      members: [{
        membership_id: "membership-1",
        identity_user_id: "user-1",
        phone: null,
        display_name: "张三",
        email: "zhangsan@example.com",
        status: "active",
        identity_status: "disabled",
        roles: ["tenant-admin"],
        joined_at: "2026-08-06T10:00:00Z",
        last_login_at: null,
        mfa_enabled: false,
      }],
    });
    const wrapper = mountPage();
    await flushPromises();

    const cells = wrapper.find(".el-table__body tr").findAll("td");
    expect(cells[2].text()).toBe("已停用");
    expect(cells[3].text()).toBe("正常");
    expect(wrapper.text()).toMatch(/非正常\s*1/);
  });

  it("sorts recent members first and combines login accounts in one column", async () => {
    api.listTenantMembers.mockResolvedValueOnce({
      members: [
        {
          membership_id: "older", identity_user_id: "older", phone: "13800000006",
          display_name: null, email: null, status: "active",
          identity_status: "active", roles: [], joined_at: "2026-08-01T10:00:00Z",
          last_login_at: null, mfa_enabled: false,
        },
        {
          membership_id: "newer", identity_user_id: "newer", phone: "13800000005",
          display_name: "新成员", email: "newer@example.com", status: "active",
          identity_status: "active", roles: [], joined_at: "2026-08-02T10:00:00Z",
          last_login_at: null, mfa_enabled: false,
        },
      ],
    });
    const wrapper = mountPage();
    await flushPromises();

    const rows = wrapper.findAll(".el-table__body tr").map((row) => row.text());
    expect(rows[0]).toContain("新成员");
    const olderCells = wrapper.findAll(".el-table__body tr")[1].findAll("td");
    expect(olderCells[0].text()).toBe("—");
    expect(olderCells[1].text()).toBe("13800000006");
    const newerCells = wrapper.findAll(".el-table__body tr")[0].findAll("td");
    expect(newerCells[1].text()).toBe("newer@example.com / 13800000005");
  });

  it("shows all role names as one field on a single line", async () => {
    api.listTenantRoles.mockResolvedValueOnce({
      roles: [
        { id: "r1", code: "r1", name: "角色一" },
        { id: "r2", code: "r2", name: "角色二" },
        { id: "r3", code: "r3", name: "角色三" },
      ],
    });
    api.listTenantMembers.mockResolvedValueOnce({
      members: [{
        membership_id: "membership-1", identity_user_id: "user-1",
        phone: null, display_name: "张三", email: "zhangsan@example.com",
        status: "disabled", identity_status: "active", roles: ["r1", "r2", "r3"],
        joined_at: "2026-08-06T10:00:00Z", last_login_at: null, mfa_enabled: false,
      }],
    });
    const wrapper = mountPage();
    await flushPromises();

    const cells = wrapper.find(".el-table__body tr").findAll("td");
    expect(cells[2].text()).toBe("正常");
    expect(cells[3].text()).toBe("已停用");
    expect(cells[4].text()).toBe("角色一、角色二、角色三");
    expect(cells[4].find(".role-summary").attributes("title")).toBe("角色一、角色二、角色三");
  });

  it("removes another member after confirmation and keeps the current account", async () => {
    api.listTenantMembers.mockResolvedValue({
      members: [
        {
          membership_id: "membership-1",
          identity_user_id: "user-1",
          phone: null,
          display_name: "张三",
          email: "zhangsan@example.com",
          status: "active",
          identity_status: "active",
          roles: ["tenant-admin"],
          joined_at: "2026-08-06T10:00:00Z",
          last_login_at: null,
          mfa_enabled: false,
        },
        {
          membership_id: "membership-2",
          identity_user_id: "user-2",
          phone: null,
          display_name: "李四",
          email: "lisi@example.com",
          status: "active",
          identity_status: "active",
          roles: [],
          joined_at: "2026-08-06T11:00:00Z",
          last_login_at: null,
          mfa_enabled: false,
        },
      ],
    });
    api.deleteTenantMember.mockResolvedValue(undefined);
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    const wrapper = mountPage();
    await flushPromises();

    const deleteButtons = wrapper.findAll("[data-action='delete-user']");
    expect(deleteButtons).toHaveLength(1);
    await deleteButtons[0].trigger("click");
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalled();
    expect(api.deleteTenantMember).toHaveBeenCalledWith("tenant-1", "user-2");
    expect(wrapper.text()).toContain("已将「李四」移出当前租户");
    confirmSpy.mockRestore();
  });
});
