import ElementPlus from "element-plus";
import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import PermissionPicker from "./PermissionPicker.vue";

describe("PermissionPicker", () => {
  const permissions = [
    {
      code: "material:read",
      scope: "tenant",
      category: "material",
      category_name: "物料中心",
      category_order: 50,
      description: "材料库读取",
    },
    {
      code: "admin:config:write",
      scope: "tenant",
      category: "system",
      category_name: "系统设置",
      category_order: 60,
      description: "运营配置写入",
    },
    {
      code: "design_asset:publish",
      scope: "tenant",
      category: "business",
      category_name: "业务管理",
      category_order: 20,
      description: "3D 家具发布",
    },
  ];

  function mountPicker(modelValue: string[] = []) {
    return mount(PermissionPicker, {
      props: { modelValue, permissions },
      global: { plugins: [ElementPlus] },
    });
  }

  it("browses the backend permission catalog by category", async () => {
    const wrapper = mountPicker();

    expect(wrapper.findAll(".perm-tab").map((tab) => tab.text())).toEqual([
      "业务管理0/1",
      "物料中心0/1",
      "系统设置0/1",
    ]);
    expect(wrapper.text()).toContain("3D 家具发布");
    expect(wrapper.text()).toContain("design_asset:publish");
    expect(wrapper.text()).not.toContain("运营配置写入");

    const systemTab = wrapper.findAll(".perm-tab")
      .find((tab) => tab.text().includes("系统设置"));
    await systemTab?.trigger("click");

    expect(wrapper.text()).toContain("运营配置写入");
    expect(wrapper.text()).toContain("admin:config:write");
    expect(wrapper.text()).not.toContain("材料库读取");
  });

  it("searches permission names and codes across all categories", async () => {
    const wrapper = mountPicker();

    await wrapper.get('input[placeholder="搜索权限名称或 Code"]').setValue("publish");

    expect(wrapper.text()).toContain("找到 1 项权限");
    expect(wrapper.text()).toContain("3D 家具发布");
    expect(wrapper.text()).toContain("design_asset:publish");
    expect(wrapper.text()).not.toContain("材料库读取");
  });

  it("supports global and current-category bulk selection", async () => {
    const wrapper = mountPicker(["admin:config:write"]);

    const materialTab = wrapper.findAll(".perm-tab")
      .find((tab) => tab.text().includes("物料中心"));
    await materialTab?.trigger("click");

    const selectGroup = wrapper.findAll("button")
      .find((button) => button.text() === "本组全选");
    await selectGroup?.trigger("click");

    let updates = wrapper.emitted("update:modelValue") ?? [];
    expect(updates[updates.length - 1]?.[0]).toEqual([
      "admin:config:write",
      "material:read",
    ]);

    const selectAll = wrapper.findAll("button")
      .find((button) => button.text() === "全部选择");
    await selectAll?.trigger("click");

    updates = wrapper.emitted("update:modelValue") ?? [];
    expect(updates[updates.length - 1]?.[0]).toEqual(
      permissions.map((permission) => permission.code),
    );
  });

  it("clears only the active category without losing other selections", async () => {
    const wrapper = mount(PermissionPicker, {
      props: {
        modelValue: ["material:read", "admin:config:write"],
        permissions,
      },
      global: { plugins: [ElementPlus] },
    });

    const materialTab = wrapper.findAll(".perm-tab")
      .find((tab) => tab.text().includes("物料中心"));
    await materialTab?.trigger("click");

    const clearGroup = wrapper.findAll("button")
      .find((button) => button.text() === "清空本组");
    await clearGroup?.trigger("click");

    const updates = wrapper.emitted("update:modelValue") ?? [];
    expect(updates[updates.length - 1]?.[0]).toEqual(["admin:config:write"]);
  });
});
