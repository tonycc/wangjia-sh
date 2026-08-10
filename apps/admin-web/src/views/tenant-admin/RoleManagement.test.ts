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
          name: "租户管理员",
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
});
