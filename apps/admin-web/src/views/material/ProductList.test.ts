import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductList from "./ProductList.vue";

const push = vi.fn();
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

describe("ProductList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
  });

  it("renders category filters and product cards from mock data", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find('[data-section="engineering-categories"]').exists()).toBe(true);
    expect(wrapper.find('[data-section="material-types"]').exists()).toBe(true);
    expect(wrapper.findAll("[data-product-card]").length).toBeGreaterThanOrEqual(4);
    expect(wrapper.text()).toContain("佛山照明嵌入可调式LED射灯");

    await wrapper.get('[data-filter-category="category-fridge"]').trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("容声冰箱-BCD-125D11D");
    expect(wrapper.text()).toContain("海信冰箱-BCD-177FQ");
    expect(wrapper.text()).not.toContain("佛山照明嵌入可调式LED射灯");
  });

  it("opens product detail when a card is clicked", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    await wrapper.get('[data-product-card="product-fsl-spotlight-standard"]').trigger("click");

    expect(push).toHaveBeenCalledWith("/supply/materials/products/product-fsl-spotlight-standard");
  });
});
