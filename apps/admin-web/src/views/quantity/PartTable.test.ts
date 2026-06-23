import { mount } from "@vue/test-utils";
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
  mapped_sku_name: "胡桃木地柜",
  unit_price: "99.00",
  subtotal: "198.00",
}];

describe("PartTable", () => {
  it("lets a designer match materials without rendering prices", () => {
    const wrapper = mount(PartTable, {
      props: { parts, canWrite: true, canReadPrices: false },
    });

    expect(wrapper.text()).toContain("胡桃木地柜");
    expect(wrapper.text()).toContain("匹配物料");
    expect(wrapper.text()).not.toContain("单价");
    expect(wrapper.text()).not.toContain("99.00");
  });

  it("shows unit price and subtotal to an operator", () => {
    const wrapper = mount(PartTable, {
      props: { parts, canWrite: true, canReadPrices: true },
    });

    expect(wrapper.text()).toContain("单价");
    expect(wrapper.text()).toContain("99.00");
    expect(wrapper.text()).toContain("198.00");
  });
});
