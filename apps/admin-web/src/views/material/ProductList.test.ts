import { createPinia, setActivePinia } from "pinia";
import ElementPlus, { ElSelect } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductList from "./ProductList.vue";

const push = vi.fn();
const createProduct = vi.hoisted(() => vi.fn());
const listSkus = vi.hoisted(() => vi.fn());
const deleteProduct = vi.hoisted(() => vi.fn());
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));
vi.mock("../../material/materialRepository", () => ({
  materialRepository: {
    listCategories: vi.fn(async () => ({
      categories: [{
        id: "appliance",
        code: "appliance",
        name: "厨卫电器",
        parent_id: null,
        sort_order: 10,
        description: null,
        children: [{
          id: "fridge",
          code: "fridge",
          name: "冰箱",
          parent_id: "appliance",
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
    listTagGroups: vi.fn(async () => [{
      id: "origin",
      code: "origin",
      name: "产地",
      description: null,
      sort_order: 10,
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
    }]),
    listProducts: vi.fn(async () => ({
      products: [{
        id: "product-fridge",
        code: "fridge-001",
        name: "进口双门冰箱",
        category_id: "fridge",
        brand_id: "brand",
        description: null,
        price: "¥128.00",
        created_at: "2026-07-30T10:00:00Z",
        updated_at: "2026-07-31T12:30:00Z",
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
      }],
    })),
    createProduct,
    listSkus,
    deleteProduct,
  },
}));

describe("ProductList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    push.mockReset();
    createProduct.mockReset();
    listSkus.mockReset();
    deleteProduct.mockReset();
    createProduct.mockResolvedValue({
      id: "product-created",
      code: "prod_123456789A",
      name: "新产品",
      category_id: "fridge",
      brand_id: null,
      description: null,
      status: "active",
      tags: [],
    });
    listSkus.mockResolvedValue([
      {
        id: "sku-fridge",
        code: "sku_FRIDGE001",
        name: "进口双门冰箱标准款",
        product_id: "product-fridge",
        spec: "600mm",
        unit: "台",
        status: "active",
        created_at: null,
        updated_at: null,
      },
    ]);
    deleteProduct.mockResolvedValue(undefined);
  });

  it("renders products from real-repository-shaped data", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("进口双门冰箱");
    expect(wrapper.text()).toContain("产品编号");
    expect(wrapper.text()).not.toContain("产品 Code");
    expect(wrapper.text()).toContain("厨卫电器");
    expect(wrapper.text()).toContain("冰箱");
    expect(wrapper.text()).toContain("进口");
    expect(wrapper.text()).toContain("¥128.00");
    expect(wrapper.text()).toContain("创建时间");
    expect(wrapper.text()).toContain("更新时间");
    expect(wrapper.text()).toContain("2026-07-30 18:00");
    expect(wrapper.text()).toContain("2026-07-31 20:30");
  });

  it("renders pagination for the filtered product list", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find(".product-pagination").exists()).toBe(true);
    expect(wrapper.find(".el-pagination__total").text()).toContain("1");
  });

  it("opens product detail", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const detailButton = wrapper.findAll("button").find((button) => button.text() === "详情");
    expect(detailButton).toBeDefined();
    await detailButton!.trigger("click");

    expect(push).toHaveBeenCalledWith("/supply/materials/products/product-fridge");
  });

  it("opens a SKU confirmation dialog before deleting a product", async () => {
    const wrapper = mount(ProductList, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: {
            props: ["modelValue"],
            template: "<div v-if=\"modelValue\"><slot /><slot name=\"footer\" /></div>",
          },
        },
      },
    });
    await flushPromises();

    const deleteButton = wrapper.findAll("button").find((button) => button.text() === "删除");
    expect(deleteButton).toBeDefined();
    await deleteButton!.trigger("click");
    await flushPromises();

    expect(listSkus).toHaveBeenCalledWith("product-fridge");
    expect(wrapper.text()).toContain("进口双门冰箱标准款");
    expect(wrapper.text()).toContain("sku_FRIDGE001");
    expect(wrapper.text()).toContain("确认删除");
    expect(deleteProduct).not.toHaveBeenCalled();
  });

  it("uses cascading categories and collects the initial SKU without code inputs", async () => {
    const wrapper = mount(ProductList, {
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

    expect(wrapper.text()).toContain("一级类目");
    expect(wrapper.text()).toContain("二级类目");
    expect(wrapper.text()).toContain("品牌（选填）");
    expect(wrapper.find('[data-section="initial-sku"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("首个 SKU");
    expect(wrapper.find('input[placeholder="如：faucet_standard_01"]').exists()).toBe(false);
  });

  it("creates a product and its initial SKU without product or SKU codes", async () => {
    const wrapper = mount(ProductList, {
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

    await wrapper.get('input[data-field="product-name"]').setValue("新产品");
    await wrapper.get('input[data-field="product-price"]').setValue("128.00");
    const selects = wrapper.findAllComponents(ElSelect);
    const primarySelect = selects.find(
      (select) => select.attributes("data-field") === "product-primary-category",
    );
    const secondarySelect = selects.find(
      (select) => select.attributes("data-field") === "product-secondary-category",
    );
    const unitSelect = selects.find(
      (select) => select.attributes("data-field") === "initial-sku-unit",
    );
    expect(primarySelect).toBeDefined();
    expect(secondarySelect).toBeDefined();
    expect(unitSelect).toBeDefined();
    await primarySelect?.setValue("appliance");
    await secondarySelect?.setValue("fridge");
    await unitSelect?.setValue("piece");
    await flushPromises();

    const saveButton = wrapper.findAll("button")
      .find((button) => button.text().trim() === "保存");
    expect(saveButton).toBeDefined();
    await saveButton?.trigger("click");
    await flushPromises();

    expect(createProduct).toHaveBeenCalledWith({
      name: "新产品",
      category_id: "fridge",
      brand_id: null,
      description: null,
      price: "128.00",
      tag_ids: [],
      initial_sku: {
        name: "新产品",
        spec: null,
        unit: "piece",
      },
    });
  });
});
