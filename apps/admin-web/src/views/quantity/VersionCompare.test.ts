import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import VersionCompare from "./VersionCompare.vue";

const comparison = {
  added: [],
  deleted: [],
  changed: [{
    key: "cabinet-1:part:base:wood",
    fields: ["quantity", "unit_price"],
    before: { quantity: "1", unit_price: "99.00" },
    after: { quantity: "2", unit_price: "129.00" },
  }],
};

describe("VersionCompare", () => {
  it("hides price changes for a non-price reader", () => {
    const wrapper = mount(VersionCompare, { props: { comparison, canReadPrices: false } });

    expect(wrapper.text()).toContain("数量");
    expect(wrapper.text()).not.toContain("单价");
    expect(wrapper.text()).not.toContain("99.00");
  });

  it("shows price changes for a price reader", () => {
    const wrapper = mount(VersionCompare, { props: { comparison, canReadPrices: true } });

    expect(wrapper.text()).toContain("单价");
    expect(wrapper.text()).toContain("99.00");
    expect(wrapper.text()).toContain("129.00");
  });
});
