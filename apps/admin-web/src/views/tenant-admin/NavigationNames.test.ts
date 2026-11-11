import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NavigationNames from "./NavigationNames.vue";
import { useIdentityStore } from "../../stores/identity";

const api = vi.hoisted(() => ({
  getNavigation: vi.fn(),
  updateNavigation: vi.fn(),
}));

vi.mock("../../api/navigation", () => api);

const entries = [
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

describe("NavigationNames", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useIdentityStore().me = {
      identity_user_id: "user-1",
      subject_scope: "tenant",
      tenant: { id: "tenant-1", name: "望家" },
    } as never;
    api.getNavigation.mockReset();
    api.updateNavigation.mockReset();
    api.getNavigation.mockResolvedValue({ entries });
  });

  it("saves a custom menu name and leaves unchanged defaults out", async () => {
    api.updateNavigation.mockResolvedValue({
      entries: entries.map((entry) => (
        entry.key === "item:/supply/materials/products"
          ? { ...entry, label: "商品" }
          : entry
      )),
    });
    const wrapper = mount(NavigationNames, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const input = wrapper.get("input[aria-label='产品管理的显示名称']");
    await input.setValue("商品");
    await wrapper.get("button.el-button--primary").trigger("click");
    await flushPromises();

    expect(api.updateNavigation).toHaveBeenCalledWith("tenant-1", {
      "item:/supply/materials/products": "商品",
    });
    expect(wrapper.text()).toContain("已保存");
  });
});
