import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import QuantityList from "./QuantityList.vue";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

describe("QuantityList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
  });

  it("renders compact mock data and shows an empty state after filtering", async () => {
    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find(".data-table").exists()).toBe(true);
    expect(wrapper.text()).toContain("云栖样板间");
    expect(wrapper.text()).toContain("望江府全屋改造");
    expect(wrapper.text()).not.toContain("Not Found");

    await wrapper.get("input").setValue("没有匹配");
    await wrapper.get(".el-button--primary").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("暂无算量单");
  });

  it("opens every quantity workflow from the action column", async () => {
    const wrapper = mount(QuantityList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("查看详情");
    expect(wrapper.find('[data-action="material-matching"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="versions"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="exports"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="sync-failures"]').exists()).toBe(true);

    await wrapper.get('[data-action="material-matching"]').trigger("click");
    expect(push).toHaveBeenCalledWith("/supply/quantities/quantity-sheet-001/material-matching");
  });
});
