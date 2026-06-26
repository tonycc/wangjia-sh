import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductDetail from "./ProductDetail.vue";

vi.mock("vue-router", () => ({
  useRoute: () => ({ params: { id: "product-fsl-spotlight-standard" } }),
}));

describe("ProductDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("renders product hero, specs and detail tabs from mock data", async () => {
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("佛山照明嵌入可调式LED射灯（标准款）");
    expect(wrapper.text()).toContain("￥ 31.02");
    expect(wrapper.text()).toContain("系统编码");
    expect(wrapper.text()).toContain("SYS-c-light-jy-sd1");
    expect(wrapper.text()).toContain("产品详情");
    expect(wrapper.text()).toContain("产品参数");
    expect(wrapper.find(".product-detail-hero").exists()).toBe(true);
    expect(wrapper.find(".detail-tabs-inner").exists()).toBe(true);
    expect(wrapper.find(".detail-section-body").exists()).toBe(true);
    expect(wrapper.find(".detail-image-frame").exists()).toBe(true);
  });
});
