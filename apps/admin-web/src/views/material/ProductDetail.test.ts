import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductDetail from "./ProductDetail.vue";

vi.mock("vue-router", () => ({
  useRoute: () => ({ params: { id: "product-faucet" } }),
}));
vi.mock("../../material/materialRepository", () => ({
  materialRepository: {
    listCategories: vi.fn(async () => ({
      categories: [{
        id: "bathroom",
        code: "bathroom",
        name: "卫浴五金",
        parent_id: null,
        sort_order: 10,
        description: null,
        children: [{
          id: "faucet",
          code: "faucet",
          name: "卫浴五金龙头",
          parent_id: "bathroom",
          sort_order: 10,
          description: null,
          children: [],
        }],
      }],
    })),
    listBrands: vi.fn(async () => ({
      brands: [{
        id: "brand",
        code: "brand",
        name: "示例品牌",
        country: "中国",
        description: null,
        status: "active",
      }],
    })),
    getProduct: vi.fn(async () => ({
      id: "product-faucet",
      code: "faucet-001",
      name: "恒温淋浴龙头",
      category_id: "faucet",
      brand_id: "brand",
      description: "卫浴产品说明",
      status: "active",
      tags: [{
        id: "imported",
        group_id: "origin",
        code: "imported",
        name: "进口",
        description: null,
        sort_order: 10,
        status: "active",
      }],
      created_at: "2026-07-30T10:00:00Z",
      updated_at: "2026-07-30T10:00:00Z",
    })),
  },
}));

describe("ProductDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("renders backend product fields and tags", async () => {
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("恒温淋浴龙头");
    expect(wrapper.text()).toContain("产品编号");
    expect(wrapper.text()).not.toContain("产品 Code");
    expect(wrapper.text()).toContain("卫浴五金 / 卫浴五金龙头");
    expect(wrapper.text()).toContain("示例品牌");
    expect(wrapper.text()).toContain("进口");
    expect(wrapper.text()).not.toContain("集采价");
  });
});
