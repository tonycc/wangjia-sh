import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PermissionCatalog from "./PermissionCatalog.vue";

const api = vi.hoisted(() => ({
  listPermissionCatalog: vi.fn(),
  listTenantPermissions: vi.fn(),
  listTenantRoles: vi.fn(),
}));

const identity = vi.hoisted(() => ({
  subjectScope: "platform",
  tenantId: null as string | null,
}));

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return { ...original, ...api };
});

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => identity,
}));

describe("PermissionCatalog", () => {
  beforeEach(() => {
    identity.subjectScope = "platform";
    identity.tenantId = null;
    api.listPermissionCatalog.mockReset();
    api.listTenantPermissions.mockReset();
    api.listTenantRoles.mockReset();
    api.listPermissionCatalog.mockResolvedValue({
      permissions: [
        {
          code: "quantity:ingest",
          scope: "tenant",
          category: "quantity",
          category_name: "智能算量",
          category_order: 40,
          description: "智能算量 SU 同步",
          status: "active",
          assignable: true,
          system_roles: ["ops-admin"],
          custom_role_count: 2,
        },
        {
          code: "platform:user:manage",
          scope: "platform",
          category: "platform",
          category_name: "平台管理",
          category_order: 10,
          description: "管理平台用户",
          status: "active",
          assignable: false,
          system_roles: ["platform-admin"],
          custom_role_count: 0,
        },
      ],
    });
  });

  it("loads a read-only permission catalog with usage information", async () => {
    const wrapper = mount(PermissionCatalog, {
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("权限目录");
    expect(wrapper.text()).toContain("quantity:ingest");
    expect(wrapper.text()).toContain("智能算量 SU 同步");
    expect(wrapper.text()).toContain("智能算量");
    expect(wrapper.text()).toContain("系统角色引用");
    expect(wrapper.text()).toContain("自定义角色引用");
    expect(wrapper.findAll(".system-role-count")[0]?.text()).toBe("1");
    expect(wrapper.findAll(".custom-role-count")[0]?.text()).toBe("2");
    expect(wrapper.text()).not.toContain("ops-admin");
    expect(wrapper.text()).toContain("角色可分配");
    expect(wrapper.text()).not.toContain("新建权限");
  });

  it("filters permissions by keyword", async () => {
    const wrapper = mount(PermissionCatalog, {
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    await wrapper.get('input[placeholder="搜索权限名称或 Code"]').setValue("SU 同步");

    expect(wrapper.text()).toContain("quantity:ingest");
    expect(wrapper.text()).not.toContain("platform:user:manage");
    expect(wrapper.text()).toContain("共 1 项权限");
  });

  it("loads the tenant-assignable catalog in the tenant entry", async () => {
    identity.subjectScope = "tenant";
    identity.tenantId = "tenant-1";
    api.listTenantPermissions.mockResolvedValue({
      permissions: [{
        code: "quantity:ingest",
        scope: "tenant",
        category: "quantity",
        category_name: "智能算量",
        category_order: 40,
        description: "智能算量 SU 同步",
      }],
    });
    api.listTenantRoles.mockResolvedValue({
      roles: [
        {
          id: "system-role",
          code: "ops-admin",
          scope: "tenant",
          name: "运营管理员",
          is_system: true,
          tenant_id: null,
          description: null,
          permissions: ["quantity:ingest"],
        },
        ...["算量员", "项目经理", "运营审核员"].map((name, index) => ({
          id: `role-${index}`,
          code: `role-${index}`,
          scope: "tenant",
          name,
          is_system: false,
          tenant_id: "tenant-1",
          description: null,
          permissions: ["quantity:ingest"],
        })),
      ],
    });

    const wrapper = mount(PermissionCatalog, {
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    expect(api.listTenantPermissions).toHaveBeenCalledWith("tenant-1");
    expect(api.listTenantRoles).toHaveBeenCalledWith("tenant-1");
    expect(wrapper.text()).toContain("当前租户可分配给自定义角色的权限");
    expect(wrapper.text()).toContain("quantity:ingest");
    expect(wrapper.text()).toContain("智能算量");
    expect(wrapper.text()).toContain("权限分类");
    expect(wrapper.text()).toContain("运营管理员");
    expect(wrapper.text()).toContain("+1");
    expect(wrapper.find(".system-role-count").exists()).toBe(false);
    expect(wrapper.find(".custom-role-count").exists()).toBe(false);
  });
});
