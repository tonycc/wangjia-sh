import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { mount, flushPromises } from "@vue/test-utils";
import { beforeEach, describe, expect, it } from "vitest";
import CategoryTree from "./CategoryTree.vue";

describe("CategoryTree", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("shows engineering categories and material types as two maintenance areas", async () => {
    const wrapper = mount(CategoryTree, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find('[data-section="engineering-maintenance"]').exists()).toBe(true);
    expect(wrapper.find('[data-section="material-type-maintenance"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("工程分类");
    expect(wrapper.text()).toContain("材料类型");
    expect(wrapper.text()).toContain("金属");
    expect(wrapper.text()).toContain("卫浴五金龙头");

    await wrapper.get('[data-engineering-category="category-equipment"]').trigger("click");
    await flushPromises();

    expect(wrapper.find('[data-engineering-category="category-equipment"]').classes()).toContain("active");
    expect(wrapper.text()).toContain("设备下的材料类型");
    expect(wrapper.text()).toContain("冰箱");
    expect(wrapper.text()).toContain("净水器");
  });
});
