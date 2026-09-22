import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductDetail from "./ProductDetail.vue";

const listSkus = vi.hoisted(() => vi.fn());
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
      is_delivery_standard: true,
      is_centralized: false,
      remark: "仅限公区使用",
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
    listSkus,
  },
}));

const singleSkuList = [{
  id: "sku-faucet",
  code: "sku_FAUCET001",
  name: "恒温淋浴龙头标准款",
  product_id: "product-faucet",
  spec: "LM705A 银色",
  unit: "piece",
  status: "active",
  created_at: null,
  updated_at: null,
}];

describe("ProductDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    listSkus.mockReset();
    listSkus.mockResolvedValue(singleSkuList);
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
    expect(wrapper.text()).toContain("是否交付标准");
    expect(wrapper.text()).toContain("是否集采");
    expect(wrapper.text()).toContain("仅限公区使用");

    const contentTexts = wrapper.findAll(".el-descriptions__content")
      .map((content) => content.text());
    expect(contentTexts).toContain("是");
    expect(contentTexts).toContain("否");
  });

  it("folds a single SKU's spec into basic info without an SKU section", async () => {
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).not.toContain("SKU 列表");
    expect(wrapper.text()).not.toContain("sku_FAUCET001");
    expect(wrapper.text()).toContain("型号规格");
    expect(wrapper.text()).toContain("LM705A 银色");
    expect(wrapper.text()).toContain("件");
  });

  it("renders the SKU list when a product has multiple SKUs", async () => {
    listSkus.mockResolvedValue([
      ...singleSkuList,
      {
        id: "sku-faucet-2",
        code: "sku_FAUCET002",
        name: "恒温淋浴龙头加长款",
        product_id: "product-faucet",
        spec: "LM705B 黑色",
        unit: "set",
        status: "active",
        created_at: null,
        updated_at: null,
      },
    ]);
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("SKU 列表");
    expect(wrapper.text()).toContain("sku_FAUCET001");
    expect(wrapper.text()).toContain("恒温淋浴龙头加长款");
    expect(wrapper.text()).toContain("LM705B 黑色");
    expect(wrapper.text()).toContain("套");
  });
});
