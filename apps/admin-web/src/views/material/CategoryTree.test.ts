import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CategoryTree from "./CategoryTree.vue";

vi.mock("../../material/materialRepository", () => ({
  materialRepository: {
    listCategories: vi.fn(async () => ({
      categories: [
        {
          id: "bathroom",
          code: "bathroom",
          name: "卫浴五金",
          parent_id: null,
          sort_order: 10,
          description: null,
          children: [
            {
              id: "faucet",
              code: "faucet",
              name: "卫浴五金龙头",
              parent_id: "bathroom",
              sort_order: 10,
              description: null,
              children: [],
            },
          ],
        },
      ],
    })),
  },
}));

describe("CategoryTree", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("shows fixed two-level category maintenance areas", async () => {
    const wrapper = mount(CategoryTree, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find('[data-section="engineering-maintenance"]').exists()).toBe(true);
    expect(wrapper.find('[data-section="material-type-maintenance"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("一级类目");
    expect(wrapper.text()).toContain("二级类目");
    expect(wrapper.text()).toContain("卫浴五金");
    expect(wrapper.text()).toContain("卫浴五金龙头");
  });

  it("does not ask users to enter a category code", async () => {
    const wrapper = mount(CategoryTree, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: {
            template: "<div><slot /><slot name=\"footer\" /></div>",
          },
        },
      },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("一级类目名称");
    expect(wrapper.text()).not.toContain("一级类目 Code");
    expect(wrapper.text()).not.toContain("二级类目 Code");
  });
});
