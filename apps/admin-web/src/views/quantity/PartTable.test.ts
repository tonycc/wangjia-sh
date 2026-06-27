import { mount, flushPromises } from "@vue/test-utils";
import ElementPlus from "element-plus";
import { describe, expect, it } from "vitest";
import PartTable from "./PartTable.vue";

const parts = [{
  id: "part-1",
  component_id: "component-1",
  code: "cabinet-base",
  name: "地柜",
  quantity: "2",
  unit: "套",
  material_tag: "wood",
  mapped_sku_id: "product-1",
  mapped_sku_name: "胡桃木地柜",
  unit_price: "99.00",
  subtotal: "198.00",
}];

describe("PartTable", () => {
  it("lets a designer match materials via an anchored popover without rendering prices", async () => {
    const wrapper = mount(PartTable, {
      props: { parts, canWrite: true, canReadPrices: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    // 锚定式浮层触发器作为物料匹配入口
    expect(wrapper.find(".sku-trigger").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("单价");
    expect(wrapper.text()).not.toContain("99.00");
  });

  it("shows unit price and subtotal to an operator", async () => {
    const wrapper = mount(PartTable, {
      props: { parts, canWrite: true, canReadPrices: true },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("单价");
    expect(wrapper.text()).toContain("99.00");
    expect(wrapper.text()).toContain("198.00");
  });
});
