import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RoleManagement from "./RoleManagement.vue";

const api = vi.hoisted(() => ({
  createTenantRole: vi.fn(),
  deleteTenantRole: vi.fn(),
  listTenantPermissions: vi.fn(),
  listTenantRoles: vi.fn(),
  updateTenantRole: vi.fn(),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({ tenantId: "tenant-1" }),
}));

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return { ...original, ...api };
});

function mountPage() {
  return mount(RoleManagement, {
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

async function fillCreateForm(
  wrapper: ReturnType<typeof mountPage>,
  name: string,
) {
  const openButton = wrapper.findAll("button")
    .find((button) => button.text().trim() === "新建角色");
  await openButton?.trigger("click");
  await wrapper.get('input[placeholder="如：材料管理员"]').setValue(name);
}

function submitButton(wrapper: ReturnType<typeof mountPage>) {
  const button = wrapper.findAll("button")
    .find((item) => item.text().trim() === "创建");
  if (!button) throw new Error("创建按钮不存在");
  return button;
}

describe("RoleManagement", () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.listTenantRoles.mockResolvedValue({
      roles: [
        {
          id: "system-role",
          code: "tenant-admin",
          scope: "tenant",
          name: "企业管理员",
          is_system: true,
          tenant_id: null,
          description: "系统角色",
          permissions: ["tenant:role:manage"],
        },
        {
          id: "custom-role",
          code: "existing-role",
          scope: "tenant",
          name: "已有角色",
          is_system: false,
          tenant_id: "tenant-1",
          description: null,
          permissions: ["material:read"],
        },
      ],
    });
    api.listTenantPermissions.mockResolvedValue({
      permissions: [{
        code: "material:read",
        scope: "tenant",
        category: "material",
        category_name: "物料中心",
        category_order: 50,
        description: "材料库读取",
      }],
    });
    api.createTenantRole.mockResolvedValue({ roles: [] });
  });

  it("creates a role and refreshes the list", async () => {
    const wrapper = mountPage();
    await flushPromises();
    await fillCreateForm(wrapper, "新角色");

    await submitButton(wrapper).trigger("click");
    await flushPromises();

    expect(api.createTenantRole).toHaveBeenCalledWith("tenant-1", {
      name: "新角色",
      description: undefined,
      permissions: [],
    });
    expect(api.listTenantRoles).toHaveBeenCalledTimes(2);
    expect(wrapper.text()).toContain("角色创建成功");
  });

  it("shows backend failures inside the role dialog", async () => {
    api.createTenantRole.mockRejectedValue(new Error("INVALID_PERMISSIONS"));
    const wrapper = mountPage();
    await flushPromises();
    await fillCreateForm(wrapper, "重复角色");

    await submitButton(wrapper).trigger("click");
    await flushPromises();

    expect(wrapper.find(".form-error").text()).toContain("权限列表存在重复或无效数据");
  });

  it("prevents duplicate requests while creation is pending", async () => {
    let resolveRequest: ((value: { roles: never[] }) => void) | undefined;
    api.createTenantRole.mockImplementation(() => new Promise((resolve) => {
      resolveRequest = resolve;
    }));
    const wrapper = mountPage();
    await flushPromises();
    await fillCreateForm(wrapper, "提交中角色");

    await submitButton(wrapper).trigger("click");
    await submitButton(wrapper).trigger("click");

    expect(api.createTenantRole).toHaveBeenCalledOnce();
    resolveRequest?.({ roles: [] });
    await flushPromises();
  });

  it("edits project ops and supplier permissions without renaming the role", async () => {
    api.listTenantRoles.mockResolvedValue({
      roles: [
        {
          id: "admin-role",
          code: "tenant-admin",
          scope: "tenant",
          name: "企业管理员",
          is_system: true,
          tenant_id: null,
          description: "系统角色",
          permissions: ["tenant:role:manage"],
        },
        {
          id: "ops-role",
          code: "project-ops",
          scope: "tenant",
          name: "项目运营",
          is_system: true,
          tenant_id: null,
          description: "按公司查看",
          permissions: ["project:read"],
        },
        {
          id: "supplier-role",
          code: "brand-party",
          scope: "tenant",
          name: "供应商",
          is_system: true,
          tenant_id: null,
          description: "维护本供应商",
          permissions: ["material:read", "material:own:write"],
        },
        {
          id: "design-role",
          code: "design-supplier",
          scope: "tenant",
          name: "设计供应商",
          is_system: true,
          tenant_id: null,
          description: "设计供应商登录账号",
          permissions: ["overview:read", "material:read"],
        },
      ],
    });
    api.updateTenantRole.mockResolvedValue({ roles: [] });
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("系统预设，不可修改");
    const editButtons = wrapper.findAll("button")
      .filter((button) => button.text().trim() === "编辑权限");
    expect(editButtons).toHaveLength(3);

    await editButtons[1].trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("供应商必须保留材料库读取和本供应商维护权限");
    expect(wrapper.get("input[placeholder='如：材料管理员']").attributes("disabled")).toBeDefined();
    const saveButton = wrapper.findAll("button")
      .find((button) => button.text().trim() === "保存");
    await saveButton?.trigger("click");
    await flushPromises();

    expect(api.updateTenantRole).toHaveBeenCalledWith("tenant-1", "supplier-role", {
      name: "供应商",
      description: "维护本供应商",
      permissions: [
        "overview:read",
        "material:read",
        "material:own:write",
        "material:brand:manage",
        "material:product:manage",
      ],
    });

    const permissionButtons = wrapper.findAll("button")
      .filter((button) => button.text().trim() === "编辑权限");
    await permissionButtons[permissionButtons.length - 1]?.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("设计供应商的权限独立于产品供应商");
  });
});
