import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NavigationNames from "./NavigationNames.vue";
import { useIdentityStore } from "../../stores/identity";
import { useNavigationStore } from "../../stores/navigation";

const api = vi.hoisted(() => ({
  getNavigation: vi.fn(),
  updateNavigation: vi.fn(),
}));

vi.mock("../../api/navigation", () => api);

const entries = [
  {
    key: "group:overview",
    kind: "group" as const,
    parent_key: null,
    default_label: "概览",
    label: "概览",
  },
  {
    key: "item:/supply/admin",
    kind: "item" as const,
    parent_key: "group:overview",
    default_label: "概览",
    label: "概览",
  },
  {
    key: "group:material",
    kind: "group" as const,
    parent_key: null,
    default_label: "物料中心",
    label: "物料中心",
  },
  {
    key: "item:/supply/materials/products",
    kind: "item" as const,
    parent_key: "group:material",
    default_label: "产品管理",
    label: "产品管理",
  },
];

const defaultGroupOrder = ["group:overview", "group:material"];

describe("NavigationNames", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useIdentityStore().me = {
      identity_user_id: "user-1",
      subject_scope: "tenant",
      tenant: { id: "tenant-1", name: "望家" },
      permissions: ["tenant:navigation:manage"],
    } as never;
    api.getNavigation.mockReset();
    api.updateNavigation.mockReset();
    api.getNavigation.mockResolvedValue({ entries, group_order: defaultGroupOrder });
  });

  it("saves a custom menu name and leaves unchanged defaults out", async () => {
    api.updateNavigation.mockResolvedValue({
      entries: entries.map((entry) => (
        entry.key === "item:/supply/materials/products"
          ? { ...entry, label: "商品" }
          : entry
      )),
      group_order: defaultGroupOrder,
    });
    const wrapper = mount(NavigationNames, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("菜单管理");
    const input = wrapper.get("input[aria-label='产品管理的显示名称']");
    await input.setValue("商品");
    await wrapper.get("button.el-button--primary").trigger("click");
    await flushPromises();

    expect(api.updateNavigation).toHaveBeenCalledWith("tenant-1", {
      labels: { "item:/supply/materials/products": "商品" },
      group_order: defaultGroupOrder,
    });
    expect(wrapper.text()).toContain("已保存");
  });

  it("reorders top-level menu groups via move buttons and saves group_order", async () => {
    const reordered = ["group:material", "group:overview"];
    api.updateNavigation.mockResolvedValue({
      entries: [entries[2], entries[3], entries[0], entries[1]],
      group_order: reordered,
    });
    const wrapper = mount(NavigationNames, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const upFirst = wrapper.get("button[aria-label='上移概览']");
    const downLast = wrapper.get("button[aria-label='下移物料中心']");
    expect(upFirst.attributes("disabled")).toBeDefined();
    expect(downLast.attributes("disabled")).toBeDefined();

    await wrapper.get("button[aria-label='下移概览']").trigger("click");
    const cards = wrapper.findAll(".menu-group-card");
    expect(cards.map((card) => card.attributes("data-group-key"))).toEqual(reordered);

    await wrapper.get("button.el-button--primary").trigger("click");
    await flushPromises();

    expect(api.updateNavigation).toHaveBeenCalledWith("tenant-1", {
      labels: {},
      group_order: reordered,
    });
    expect(useNavigationStore().groupOrder).toEqual(reordered);
  });

  it("restores default labels and group order after confirmation", async () => {
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.updateNavigation.mockResolvedValue({
      entries,
      group_order: defaultGroupOrder,
    });
    const wrapper = mount(NavigationNames, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    await wrapper.get("button[data-action='restore-defaults']").trigger("click");
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(api.updateNavigation).toHaveBeenCalledWith("tenant-1", {
      labels: {},
      group_order: [],
    });
    expect(wrapper.text()).toContain("已恢复默认设置");
    confirmSpy.mockRestore();
  });

  it("hides write and reorder controls without manage permission", async () => {
    useIdentityStore().me = {
      identity_user_id: "user-2",
      subject_scope: "tenant",
      tenant: { id: "tenant-1", name: "望家" },
      permissions: [],
    } as never;
    const wrapper = mount(NavigationNames, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find("button[data-action='save-navigation']").exists()).toBe(false);
    expect(wrapper.find("button[data-action='restore-defaults']").exists()).toBe(false);
    expect(wrapper.find("button[data-action='move-group-up']").exists()).toBe(false);
  });
});
