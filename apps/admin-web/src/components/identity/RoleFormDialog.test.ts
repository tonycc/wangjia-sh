import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import type { PermissionInfo } from "../../api/client";
import RoleFormDialog from "./RoleFormDialog.vue";

const baseProps = {
  visible: true,
  isEdit: false,
  initialName: "",
  initialDescription: "",
  initialPermissions: [] as string[],
  availablePermissions: [] as PermissionInfo[],
  submitting: false,
  formError: "",
};

function mountDialog(props: Partial<typeof baseProps> = {}) {
  return mount(RoleFormDialog, {
    props: { ...baseProps, ...props },
    global: {
      plugins: [ElementPlus],
      stubs: {
        ElDialog: {
          template: "<div><slot /><slot name=\"footer\" /></div>",
        },
      },
    },
  });
}

function createButton(wrapper: ReturnType<typeof mountDialog>) {
  const button = wrapper.findAll("button")
    .find((item) => item.text().trim() === "创建");
  if (!button) throw new Error("创建按钮不存在");
  return button;
}

describe("RoleFormDialog", () => {
  it("shows required field errors instead of failing silently", async () => {
    const wrapper = mountDialog();

    await createButton(wrapper).trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("请输入角色名称");
    expect(wrapper.emitted("submit")).toBeUndefined();
  });

  it("submits without asking the user for a role code", async () => {
    const wrapper = mountDialog();

    await wrapper.get('input[placeholder="如：材料管理员"]').setValue("同名角色");
    await createButton(wrapper).trigger("click");
    await flushPromises();

    expect(wrapper.find('input[placeholder="如：material-operator"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("角色 Code 将由系统根据名称自动生成");
    expect(wrapper.emitted("submit")?.[0]).toEqual([{
      name: "同名角色",
      description: "",
      permissions: [],
    }]);
  });

  it("groups permissions by backend navigation categories", () => {
    const wrapper = mountDialog({
      availablePermissions: [
        {
          code: "quantity:read",
          scope: "tenant",
          category: "quantity",
          category_name: "智能算量",
          category_order: 40,
          description: "智能算量读取",
        },
        {
          code: "project:read",
          scope: "tenant",
          category: "project",
          category_name: "项目管理",
          category_order: 30,
          description: "项目查看",
        },
      ],
    });

    expect(wrapper.findAll(".perm-tab").map((tab) => tab.text())).toEqual([
      "项目管理0/1",
      "智能算量0/1",
    ]);
  });

  it("renders API errors and blocks submission while saving", async () => {
    const wrapper = mountDialog({
      formError: "权限列表存在无效数据",
      submitting: true,
    });

    expect(wrapper.find(".form-error").text()).toContain("权限列表存在无效数据");
    expect(createButton(wrapper).attributes("disabled")).toBeDefined();

    await createButton(wrapper).trigger("click");
    expect(wrapper.emitted("submit")).toBeUndefined();
  });
});
