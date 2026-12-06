import { createPinia, setActivePinia } from "pinia";
import ElementPlus, {
  ElCascader,
  ElDialog,
  ElDropdown,
  ElMessageBox,
  ElSelect,
  ElTable,
  ElUpload,
  type UploadFile,
} from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useIdentityStore } from "../../stores/identity";
import { useMaterialStore } from "../../stores/material";
import ProductList from "./ProductList.vue";

const push = vi.fn();
const route = vi.hoisted(() => ({ query: {} as Record<string, unknown> }));
const listProducts = vi.hoisted(() => vi.fn());
const createProduct = vi.hoisted(() => vi.fn());
const updateProduct = vi.hoisted(() => vi.fn());
const listSkus = vi.hoisted(() => vi.fn());
const deleteProduct = vi.hoisted(() => vi.fn());
const previewProductImport = vi.hoisted(() => vi.fn());
const downloadProductImportTemplate = vi.hoisted(() => vi.fn());
const importProducts = vi.hoisted(() => vi.fn());
const batchUpdateCategory = vi.hoisted(() => vi.fn());
const batchUploadProductImages = vi.hoisted(() => vi.fn());
const listImportBatches = vi.hoisted(() => vi.fn());
const listApprovalBatches = vi.hoisted(() => vi.fn());
const submitApprovalBatch = vi.hoisted(() => vi.fn());
vi.mock("vue-router", () => ({
  useRouter: () => ({ push }),
  useRoute: () => route,
}));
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
    listProducts,
    createProduct,
    updateProduct,
    listSkus,
    deleteProduct,
    downloadTemplate: downloadProductImportTemplate,
    previewProductImport,
    importProducts,
    batchUpdateCategory,
    batchUploadProductImages,
    listImportBatches,
    listApprovalBatches,
    submitApprovalBatch,
  },
}));

describe("ProductList", () => {
  beforeEach(() => {
    globalThis.localStorage?.clear();
    setActivePinia(createPinia());
    vi.spyOn(useIdentityStore(), "hasAnyPermission").mockImplementation(
      (...codes: string[]) => codes.includes("material:write"),
    );
    route.query = {};
    push.mockReset();
    listProducts.mockReset();
    createProduct.mockReset();
    updateProduct.mockReset();
    listSkus.mockReset();
    deleteProduct.mockReset();
    downloadProductImportTemplate.mockReset();
    previewProductImport.mockReset();
    importProducts.mockReset();
    batchUpdateCategory.mockReset();
    batchUploadProductImages.mockReset();
    listImportBatches.mockReset();
    listApprovalBatches.mockReset();
    submitApprovalBatch.mockReset();
    listImportBatches.mockResolvedValue([]);
    listApprovalBatches.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 1 });
    listProducts.mockResolvedValue({
      products: [{
        id: "product-fridge",
        code: "fridge-001",
        name: "进口双门冰箱",
        category_id: "fridge",
        brand_id: "brand",
        description: null,
        is_delivery_standard: null,
        is_centralized: null,
        remark: null,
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
    });
    updateProduct.mockResolvedValue({ id: "product-fridge" });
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
    expect(wrapper.text()).toContain("产品图片");
    expect(wrapper.text()).toContain("型号");
    expect(wrapper.text()).toContain("规格");
    expect(wrapper.text()).toContain("600mm");
    expect(wrapper.find('[aria-label="默认产品图片"]').exists()).toBe(true);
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

  it.each([
    { name: "zero prices", price: "¥0.00", expected: "¥0.00" },
    { name: "SKU price ranges", price: "¥128.00 ~ ¥256.00", expected: "¥128.00 ~ ¥256.00" },
    { name: "multiple currencies", price: "¥128.00 / USD 20.00", expected: "¥128.00 / USD 20.00" },
    { name: "missing prices", price: null, expected: "—" },
  ])("renders $name in the price column", async ({ price, expected }) => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    useMaterialStore().products[0].price = price;
    await flushPromises();

    const table = wrapper.get(".data-table");
    const priceColumnIndex = table.findAll(".el-table__header th")
      .findIndex((header) => header.text() === "价格");
    expect(priceColumnIndex).toBeGreaterThanOrEqual(0);
    expect(table.get(".el-table__row").findAll("td")[priceColumnIndex].text()).toBe(expected);
    wrapper.unmount();
  });

  it("switches to the image view and keeps card actions and selection", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find('[data-view="grid"]').exists()).toBe(false);
    useMaterialStore().productListViewMode = "grid";
    await flushPromises();

    expect(wrapper.find(".data-table").exists()).toBe(false);
    const card = wrapper.get(".product-card");
    expect(card.text()).toContain("进口双门冰箱");
    expect(card.find(".product-code").exists()).toBe(false);
    expect(card.text()).not.toContain("fridge-001");
    expect(card.get(".product-card-meta").text()).toBe("示例品牌 · 600mm");
    expect(card.text()).not.toContain("厨卫电器");
    expect(card.get(".product-card-price").text()).toBe("¥128.00");
    expect(card.find(".product-card-tags").exists()).toBe(false);
    expect(card.find(".product-tag").exists()).toBe(false);
    expect(card.find(".product-card-status").exists()).toBe(false);
    expect(card.find('[aria-label="默认产品图片"]').exists()).toBe(true);
    expect(wrapper.find(".product-pagination").exists()).toBe(true);
    expect(localStorage.getItem("material.productListViewMode")).toBe("grid");

    await card.get(".product-card-check input").setValue(true);
    await flushPromises();
    const batchButton = wrapper.findAll("button")
      .find((button) => button.text().includes("批量设置类目"));
    expect(batchButton!.text()).toContain("（1）");
    expect(batchButton!.attributes("disabled")).toBeUndefined();

    expect(push).not.toHaveBeenCalled();
    await card.trigger("click");
    expect(push).toHaveBeenCalledWith("/supply/materials/products/product-fridge");
    expect(card.findAll("button").map((button) => button.text())).not.toContain("详情");

    await card.get(".product-card-check").trigger("click");
    expect(push).toHaveBeenCalledTimes(1);
    card.findComponent(ElDropdown).vm.$emit("command", "edit");
    await flushPromises();
    const editDialog = wrapper.findAllComponents(ElDialog)
      .find((dialog) => dialog.props("title") === "编辑产品");
    expect(editDialog?.props("modelValue")).toBe(true);
    expect(push).toHaveBeenCalledTimes(1);

    useMaterialStore().productListViewMode = "table";
    await flushPromises();
    expect(wrapper.find(".data-table").exists()).toBe(true);
    expect(batchButton!.attributes("disabled")).toBeDefined();
  });

  it("renders uncategorized badge, empty price style, hides code/tags, supports image preview and keyboard navigation in grid view", async () => {
    listProducts.mockResolvedValue({
      products: [{
        id: "product-rich",
        code: "rich-001",
        name: "极简岩板餐桌",
        model: "YT-1600",
        category_id: null,
        brand_id: "brand",
        image_url: "https://images.example.com/table.webp",
        description: null,
        is_delivery_standard: null,
        is_centralized: null,
        remark: null,
        price: null,
        specs: "1600×900mm",
        created_at: "2026-07-30T10:00:00Z",
        updated_at: "2026-07-31T12:30:00Z",
        status: "discontinued",
        tags: [
          { id: "t1", group_id: "origin", code: "t1", name: "进口", description: null, sort_order: 1, status: "active" },
          { id: "t2", group_id: "origin", code: "t2", name: "环保", description: null, sort_order: 2, status: "active" },
          { id: "t3", group_id: "origin", code: "t3", name: "定制", description: null, sort_order: 3, status: "active" },
        ],
      }],
    });

    const wrapper = mount(ProductList, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElImageViewer: {
            props: ["urlList"],
            emits: ["close"],
            template: '<div data-testid="image-viewer">{{ urlList?.join(",") }}</div>',
          },
        },
      },
    });
    await flushPromises();
    // 后端已返回 specs 时不再触发 N+1 的 listSkus 请求
    expect(listSkus).not.toHaveBeenCalled();

    useMaterialStore().productListViewMode = "grid";
    useMaterialStore().productListTab = "discontinued";
    await flushPromises();

    const card = wrapper.get(".product-card");
    expect(card.get(".product-card-uncategorized").text()).toBe("未分类");
    expect(card.get(".product-card-status").text()).toBe("已下架");
    expect(card.get(".product-card-meta").text()).toBe("示例品牌 · YT-1600 · 1600×900mm");
    expect(card.get(".product-card-price").classes()).toContain("is-empty");
    expect(card.get(".product-card-price").text()).toBe("暂无价格");
    expect(card.find(".product-code").exists()).toBe(false);
    expect(card.text()).not.toContain("rich-001");
    expect(card.find(".product-card-tags").exists()).toBe(false);
    expect(card.text()).not.toContain("环保");

    // 勾选后工具条显示已选数与总数
    await card.get(".product-card-check input").setValue(true);
    await flushPromises();
    expect(wrapper.get(".product-selection-count").text()).toBe("已选 1 项");
    expect(wrapper.get(".product-total-count").text()).toBe("共 1 件产品");

    // 点击预览大图不误触发进入详情
    await card.get('[data-action="preview-image"]').trigger("click");
    await flushPromises();
    expect(push).not.toHaveBeenCalled();
    expect(wrapper.get('[data-testid="image-viewer"]').text()).toBe("https://images.example.com/table.webp");

    // Space 键支持打开产品详情
    await card.trigger("keydown", { key: " ", code: "Space" });
    expect(push).toHaveBeenCalledWith("/supply/materials/products/product-rich");
  });

  it("caches fallback SKU specs across pagination changes", async () => {
    listProducts.mockResolvedValue({
      products: [
        {
          id: "p-1",
          code: "code-1",
          name: "产品一",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥10.00",
          created_at: "2026-07-30T10:00:00Z",
          updated_at: "2026-07-31T12:30:00Z",
          status: "active",
          tags: [],
        },
        {
          id: "p-2",
          code: "code-2",
          name: "产品二",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥20.00",
          created_at: "2026-07-30T10:00:00Z",
          updated_at: "2026-07-31T12:30:00Z",
          status: "active",
          tags: [],
        },
      ],
    });
    const store = useMaterialStore();
    store.productListPageSize = 1;
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    expect(listSkus).toHaveBeenCalledTimes(1);
    expect(listSkus).toHaveBeenCalledWith("p-1");

    store.productListCurrentPage = 2;
    await flushPromises();
    expect(listSkus).toHaveBeenCalledTimes(2);
    expect(listSkus).toHaveBeenLastCalledWith("p-2");

    // 切回第 1 页命中缓存，不再重复请求
    store.productListCurrentPage = 1;
    await flushPromises();
    expect(listSkus).toHaveBeenCalledTimes(2);
    wrapper.unmount();
  });

  it("hides write controls for read-only users in both table and grid views", async () => {
    vi.mocked(useIdentityStore().hasAnyPermission).mockReturnValue(false);
    listProducts.mockResolvedValue({
      products: [{
        id: "product-ro",
        code: "ro-001",
        name: "只读产品",
        category_id: "fridge",
        brand_id: "brand",
        image_url: "https://images.example.com/ro.webp",
        description: null,
        is_delivery_standard: null,
        is_centralized: null,
        remark: null,
        price: "¥99.00",
        specs: "标准款",
        created_at: "2026-07-30T10:00:00Z",
        updated_at: "2026-07-31T12:30:00Z",
        status: "active",
        tags: [],
      }],
    });

    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find(".filter-actions").exists()).toBe(false);
    expect(wrapper.text()).toContain("详情");
    expect(wrapper.text()).not.toContain("编辑");
    expect(wrapper.text()).not.toContain("删除");

    useMaterialStore().productListViewMode = "grid";
    await flushPromises();

    const card = wrapper.get(".product-card");
    expect(wrapper.find('[data-action="grid-select-all"]').exists()).toBe(false);
    expect(card.find(".product-card-check").exists()).toBe(false);
    expect(card.find(".product-card-more").exists()).toBe(false);
    expect(card.find('[data-action="preview-image"]').exists()).toBe(true);
    await card.trigger("click");
    expect(push).toHaveBeenCalledWith("/supply/materials/products/product-ro");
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
      model: null,
      category_id: "fridge",
      brand_id: null,
      description: null,
      is_delivery_standard: null,
      is_centralized: null,
      remark: null,
      price: "128.00",
      valid_until: null,
      tag_ids: [],
      initial_sku: {
        name: "新产品",
        spec: null,
        unit: "piece",
      },
    });
  });

  it("edits an uncategorized product without sending category_id", async () => {
    listProducts.mockResolvedValue({
      products: [{
        id: "product-uncat",
        code: "prod_ABC123",
        name: "未分类石材",
        category_id: null,
        brand_id: "brand",
        description: null,
        is_delivery_standard: true,
        is_centralized: null,
        remark: null,
        price: null,
        created_at: null,
        updated_at: null,
        status: "active",
        tags: [],
      }],
    });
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

    const editButton = wrapper.findAll("button").find((button) => button.text() === "编辑");
    expect(editButton).toBeDefined();
    await editButton!.trigger("click");
    await flushPromises();

    const nameInput = wrapper.get('input[data-field="product-name"]');
    expect((nameInput.element as HTMLInputElement).value).toBe("未分类石材");
    await nameInput.setValue("改名石材");

    const saveButton = wrapper.findAll("button")
      .find((button) => button.text().trim() === "保存");
    expect(saveButton).toBeDefined();
    await saveButton?.trigger("click");
    await flushPromises();

    expect(updateProduct).toHaveBeenCalledTimes(1);
    const [productId, payload] = updateProduct.mock.calls[0];
    expect(productId).toBe("product-uncat");
    expect(payload).toMatchObject({ name: "改名石材", brand_id: "brand" });
    expect("category_id" in payload).toBe(false);
  });

  it("opens from a secondary category link with that category selected", async () => {
    route.query = { secondary_category_id: "fridge" };
    listProducts.mockResolvedValue({
      products: [
        {
          id: "product-fridge",
          code: "fridge-001",
          name: "进口双门冰箱",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥128.00",
          created_at: null,
          updated_at: null,
          status: "active",
          tags: [],
        },
        {
          id: "product-other",
          code: "other-001",
          name: "其他类目产品",
          category_id: "other",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: null,
          created_at: null,
          updated_at: null,
          status: "active",
          tags: [],
        },
      ],
    });
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const selects = wrapper.findAllComponents(ElSelect);
    const primarySelect = selects.find(
      (select) => select.attributes("data-field") === "filter-primary-category",
    );
    const secondarySelect = selects.find(
      (select) => select.attributes("data-field") === "filter-secondary-category",
    );
    expect(primarySelect?.props("modelValue")).toBe("appliance");
    expect(secondarySelect?.props("modelValue")).toBe("fridge");
    expect(wrapper.text()).toContain("进口双门冰箱");
    expect(wrapper.text()).not.toContain("其他类目产品");
  });

  it("opens from a brand link with that brand selected", async () => {
    route.query = { brand_id: "brand" };
    listProducts.mockResolvedValue({
      products: [
        {
          id: "product-brand",
          code: "brand-001",
          name: "示例品牌冰箱",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥128.00",
          created_at: null,
          updated_at: null,
          status: "active",
          tags: [],
        },
        {
          id: "product-other",
          code: "other-001",
          name: "其他品牌产品",
          category_id: "fridge",
          brand_id: "other-brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥88.00",
          created_at: null,
          updated_at: null,
          status: "active",
          tags: [],
        },
      ],
    });
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const brandSelect = wrapper.findAllComponents(ElSelect).find(
      (select) => select.attributes("data-field") === "filter-brand",
    );
    expect(brandSelect?.props("modelValue")).toBe("brand");
    expect(wrapper.text()).toContain("示例品牌冰箱");
    expect(wrapper.text()).not.toContain("其他品牌产品");
  });

  it("filters uncategorized products via the 未设置 option", async () => {
    listProducts.mockResolvedValue({
      products: [
        {
          id: "product-fridge",
          code: "fridge-001",
          name: "进口双门冰箱",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥128.00",
          created_at: null,
          updated_at: null,
          status: "active",
          tags: [],
        },
        {
          id: "product-uncat",
          code: "prod_ABC123",
          name: "未分类石材",
          category_id: null,
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: null,
          created_at: null,
          updated_at: null,
          status: "active",
          tags: [],
        },
      ],
    });
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("进口双门冰箱");
    expect(wrapper.text()).toContain("未分类石材");

    const selects = wrapper.findAllComponents(ElSelect);
    const secondarySelect = selects.find(
      (select) => select.attributes("data-field") === "filter-secondary-category",
    );
    expect(secondarySelect).toBeDefined();
    await secondarySelect?.setValue("__uncategorized__");
    await flushPromises();

    expect(wrapper.text()).toContain("未分类石材");
    expect(wrapper.text()).not.toContain("进口双门冰箱");

    const primarySelect = selects.find(
      (select) => select.attributes("data-field") === "filter-primary-category",
    );
    expect(primarySelect?.props("modelValue")).toBe("__uncategorized__");
  });

  it("keeps filter conditions after remounting (detail page round-trip)", async () => {
    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const secondarySelect = wrapper.findAllComponents(ElSelect).find(
      (select) => select.attributes("data-field") === "filter-secondary-category",
    );
    await secondarySelect?.setValue("__uncategorized__");
    await wrapper.get('input[placeholder="搜索产品名称或产品编号"]').setValue("石材");
    await flushPromises();
    wrapper.unmount();

    // 模拟从详情页返回:同一 Pinia 下重新挂载,筛选条件保留
    const remounted = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    const remountedSelects = remounted.findAllComponents(ElSelect);
    const primarySelect = remountedSelects.find(
      (select) => select.attributes("data-field") === "filter-primary-category",
    );
    const remountedSecondary = remountedSelects.find(
      (select) => select.attributes("data-field") === "filter-secondary-category",
    );
    expect(primarySelect?.props("modelValue")).toBe("__uncategorized__");
    expect(remountedSecondary?.props("modelValue")).toBe("__uncategorized__");
    expect(
      (remounted.get('input[placeholder="搜索产品名称或产品编号"]').element as HTMLInputElement).value,
    ).toBe("石材");
  });

  it("parses an Excel file and imports named rows with empty category", async () => {
    previewProductImport.mockResolvedValue({
      file_name: "清单.xlsx",
      sheet_name: "公区",
      total: 2,
      rows: [
        {
          row_no: 4,
          source_code: "ST.01",
          section: "石材（ST）",
          name: "石材",
          usage: "电梯门套线",
          brand_name: "云山石业",
          spec: "LM705A",
          is_delivery_standard: true,
          is_centralized: true,
          remark: null,
          error: null,
        },
        {
          row_no: 5,
          source_code: "ST.02",
          section: "石材（ST）",
          name: null,
          usage: null,
          brand_name: null,
          spec: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          error: "缺少名称",
        },
      ],
      skipped: [{ row_no: 8, reason: "非物料行（缺少编号和名称）" }],
    });
    importProducts.mockResolvedValue({
      total: 1,
      created: 1,
      failed: 0,
      results: [
        { row_no: 4, status: "created", product_id: "prod-1", code: "prod_ABC", error: null },
      ],
    });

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

    const importButton = wrapper.findAll("button")
      .find((button) => button.text() === "导入产品");
    expect(importButton).toBeDefined();
    await importButton!.trigger("click");
    await flushPromises();

    const upload = wrapper.findComponent(ElUpload);
    expect(upload.exists()).toBe(true);
    const uploadFile: UploadFile = {
      raw: new File(["x"], "清单.xlsx") as UploadFile["raw"],
      name: "清单.xlsx",
      status: "ready",
      uid: 1,
    };
    upload.props("onChange")!(uploadFile, [uploadFile]);
    await flushPromises();

    const parseButton = wrapper.findAll("button")
      .find((button) => button.text().includes("解析文件"));
    expect(parseButton).toBeDefined();
    await parseButton!.trigger("click");
    await flushPromises();

    expect(previewProductImport).toHaveBeenCalled();
    expect(wrapper.text()).toContain("已解析 2 条物料行");
    expect(wrapper.text()).toContain("石材（ST）");
    expect(wrapper.text()).toContain("1 / 2 行可导入");

    const confirmButton = wrapper.findAll("button")
      .find((button) => button.text().includes("确认导入"));
    expect(confirmButton).toBeDefined();
    expect(confirmButton!.text()).toContain("确认导入（1）");
    await confirmButton!.trigger("click");
    await flushPromises();

    // 导入不再要求类目:请求体不含 category_id,缺名称行被过滤
    expect(importProducts).toHaveBeenCalledWith([
      {
        row_no: 4,
        name: "石材",
        model: null,
        brand_name: "云山石业",
        sku_name: "石材",
        spec: "LM705A",
        unit: "piece",
        price: null,
        valid_until: null,
        usage: "电梯门套线",
        remark: null,
        is_delivery_standard: true,
        is_centralized: true,
        temp_image_key: null,
      },
    ], "清单.xlsx");
    expect(wrapper.text()).toContain("导入完成：成功 1 条，失败 0 条");
  });

  it("parses a zip package with images and submits temp_image_key", async () => {
    previewProductImport.mockResolvedValue({
      file_name: "物料包.zip",
      sheet_name: "清单",
      total: 1,
      rows: [
        {
          row_no: 2,
          source_code: "FL-01",
          section: "地板",
          name: "实木复合地板",
          usage: "客厅",
          brand_name: "圣象",
          spec: "1200x190x15mm",
          image_filename: "floor.png",
          image_preview_url: "https://mock.storage/floor.png",
          temp_image_key: "tenants/t1/materials/temp_imports/b1/img1.png",
          is_delivery_standard: true,
          is_centralized: false,
          remark: null,
          error: null,
        },
      ],
      skipped: [],
    });
    importProducts.mockResolvedValue({
      total: 1,
      created: 1,
      failed: 0,
      results: [
        { row_no: 2, status: "created", product_id: "prod-2", code: "prod_XYZ", error: null },
      ],
    });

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

    const importButton = wrapper.findAll("button")
      .find((button) => button.text() === "导入产品");
    await importButton!.trigger("click");
    await flushPromises();

    const upload = wrapper.findComponent(ElUpload);
    const uploadFile: UploadFile = {
      raw: new File(["zip-bytes"], "物料包.zip") as UploadFile["raw"],
      name: "物料包.zip",
      status: "ready",
      uid: 2,
    };
    upload.props("onChange")!(uploadFile, [uploadFile]);
    await flushPromises();

    const parseButton = wrapper.findAll("button")
      .find((button) => button.text().includes("解析文件"));
    await parseButton!.trigger("click");
    await flushPromises();

    expect(previewProductImport).toHaveBeenCalled();
    expect(wrapper.text()).toContain("已解析 1 条物料行");
    expect(wrapper.text()).toContain("FL-01");

    const confirmButton = wrapper.findAll("button")
      .find((button) => button.text().includes("确认导入"));
    await confirmButton!.trigger("click");
    await flushPromises();

    expect(importProducts).toHaveBeenCalledWith([
      {
        row_no: 2,
        name: "实木复合地板",
        model: null,
        brand_name: "圣象",
        sku_name: "实木复合地板",
        spec: "1200x190x15mm",
        unit: "piece",
        price: null,
        valid_until: null,
        usage: "客厅",
        remark: null,
        is_delivery_standard: true,
        is_centralized: false,
        temp_image_key: "tenants/t1/materials/temp_imports/b1/img1.png",
      },
    ], "物料包.zip");
  });

  it("downloads product import template from the import dialog", async () => {
    const fakeBlob = new Blob(["test-xlsx"], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    downloadProductImportTemplate.mockResolvedValue(fakeBlob);

    const createObjectURL = vi.fn(() => "blob:mock-url");
    const revokeObjectURL = vi.fn();
    window.URL.createObjectURL = createObjectURL;
    window.URL.revokeObjectURL = revokeObjectURL;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    try {
      const wrapper = mount(ProductList, {
        global: { plugins: [ElementPlus] },
      });
      await flushPromises();

      // 打开导入弹窗
      const importButton = wrapper.findAll("button").find((b) => b.text().includes("导入产品"));
      expect(importButton).toBeDefined();
      await importButton!.trigger("click");
      await flushPromises();

      // 找到下载模版按钮
      const downloadButton = wrapper
        .findAll("button")
        .find((b) => b.text().includes("下载产品导入模版"));
      expect(downloadButton).toBeDefined();

      await downloadButton!.trigger("click");
      await flushPromises();

      expect(downloadProductImportTemplate).toHaveBeenCalled();
      expect(createObjectURL).toHaveBeenCalledWith(fakeBlob);
      expect(clickSpy).toHaveBeenCalled();
      expect(revokeObjectURL).toHaveBeenCalledWith("blob:mock-url");
    } finally {
      clickSpy.mockRestore();
    }
  });

  it("batch-assigns a second-level category to selected products", async () => {
    batchUpdateCategory.mockResolvedValue({
      total: 1,
      updated: 1,
      failed: 0,
      results: [{ product_id: "product-fridge", status: "updated", error: null }],
    });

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

    const batchButton = wrapper.findAll("button")
      .find((button) => button.text().includes("批量设置类目"));
    expect(batchButton).toBeDefined();
    expect(batchButton!.attributes("disabled")).toBeDefined();

    const table = wrapper.findComponent(ElTable);
    table.vm.$emit("selection-change", [
      { id: "product-fridge", name: "进口双门冰箱", category_id: null },
    ]);
    await flushPromises();

    const batchButtonAfter = wrapper.findAll("button")
      .find((button) => button.text().includes("批量设置类目"));
    await batchButtonAfter!.trigger("click");
    await flushPromises();

    const cascader = wrapper.findAllComponents(ElCascader)
      .find((item) => item.props("placeholder") === "一级类目 / 二级类目");
    expect(cascader).toBeDefined();
    cascader!.vm.$emit("update:modelValue", ["appliance", "fridge"]);
    await flushPromises();

    const confirmButton = wrapper.findAll("button")
      .find((button) => button.text().trim() === "确定");
    expect(confirmButton).toBeDefined();
    await confirmButton!.trigger("click");
    await flushPromises();

    expect(batchUpdateCategory).toHaveBeenCalledWith(["product-fridge"], "fridge");
  });

  it("handles batch uploading product images via zip", async () => {
    batchUploadProductImages.mockResolvedValue({
      total_images: 2,
      matched_count: 1,
      unmatched_count: 1,
      matched: [
        {
          filename: "冰箱.png",
          product_id: "product-fridge",
          product_name: "双门冰箱",
          product_code: "fridge-001",
          status: "updated",
        },
      ],
      unmatched: [
        {
          filename: "unknown.png",
          reason: "未找到匹配的产品",
        },
      ],
    });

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

    const batchImageButton = wrapper.findAll("button")
      .find((button) => button.text().includes("批量上传图片"));
    expect(batchImageButton).toBeDefined();
    await batchImageButton!.trigger("click");
    await flushPromises();

    const uploads = wrapper.findAllComponents(ElUpload);
    const zipUpload = uploads.find((u) => u.props("accept") === ".zip");
    expect(zipUpload).toBeDefined();

    const testFile = new File(["zip-content"], "images.zip") as UploadFile["raw"];
    const uploadFile: UploadFile = {
      raw: testFile,
      name: "images.zip",
      status: "ready",
      uid: 10,
    };
    zipUpload!.props("onChange")!(uploadFile, [uploadFile]);
    await flushPromises();

    const submitButton = wrapper.findAll("button")
      .find((button) => button.text().includes("开始上传并匹配"));
    expect(submitButton).toBeDefined();
    await submitButton!.trigger("click");
    await flushPromises();

    expect(batchUploadProductImages).toHaveBeenCalledWith(testFile);
    expect(wrapper.text()).toContain("图片批量更新完成：成功关联 1 张，未匹配 1 张（共 2 张图片）");
    expect(wrapper.text()).toContain("未找到匹配的产品");
    expect(wrapper.text()).toContain("双门冰箱");
  });

  it("displays product validity and expired badges and filters expired products", async () => {
    listProducts.mockResolvedValue({
      products: [
        {
          id: "p-valid",
          code: "valid-001",
          name: "有效产品",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥100.00",
          specs: "标准",
          valid_until: "2099-12-31",
          is_expired: false,
          created_at: "2026-07-30T10:00:00Z",
          updated_at: "2026-07-31T12:30:00Z",
          status: "active",
          tags: [],
        },
        {
          id: "p-expired",
          code: "exp-001",
          name: "过期产品",
          category_id: "fridge",
          brand_id: "brand",
          description: null,
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          price: "¥200.00",
          specs: "标准",
          valid_until: "2020-01-01",
          is_expired: true,
          created_at: "2026-07-30T10:00:00Z",
          updated_at: "2026-07-31T12:30:00Z",
          status: "active",
          tags: [],
        },
      ],
    });

    const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("有效期");
    expect(wrapper.text()).toContain("2099-12-31");
    expect(wrapper.text()).toContain("2020-01-01");
    expect(wrapper.text()).toContain("已过期");

    const store = useMaterialStore();
    store.productListStatusFilter = "expired";
    await flushPromises();
    expect(wrapper.text()).toContain("过期产品");
    expect(wrapper.text()).not.toContain("有效产品");

    store.productListViewMode = "grid";
    await flushPromises();
    const card = wrapper.get(".product-card");
    expect(card.classes()).toContain("is-expired");
    expect(card.get(".product-card-expired").text()).toBe("已过期");
  });

  it("requires price and validity for supplier imports and submits them when filled", async () => {
    const identity = useIdentityStore();
    vi.spyOn(identity, "hasPermission").mockImplementation(
      (code: string) => code === "material:own:write",
    );
    vi.mocked(identity.hasAnyPermission).mockImplementation(
      (...codes: string[]) => codes.includes("material:own:write"),
    );

    previewProductImport.mockResolvedValue({
      file_name: "supplier.xlsx",
      sheet_name: "物料清单",
      total: 1,
      skipped: [],
      rows: [
        {
          row_no: 2,
          source_code: "ST.01",
          section: "石材（ST）",
          name: "供应商大理石",
          model: "YSB-800",
          usage: "客厅",
          brand_name: "示例品牌",
          spec: "800x800mm",
          price: null,
          valid_until: null,
          is_delivery_standard: true,
          is_centralized: false,
          remark: null,
          error: "缺少价格；缺少有效期",
        },
      ],
    });
    importProducts.mockResolvedValue({
      total: 1,
      created: 1,
      failed: 0,
      results: [{ row_no: 2, status: "created", product_id: "p-new", code: "prod_NEW" }],
    });

    const wrapper = mount(ProductList, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: {
            props: ["modelValue"],
            template: "<div v-if=\"modelValue\"><slot /><slot name=\"footer\" /></div>",
          },
          ElDatePicker: {
            inheritAttrs: false,
            props: ["modelValue"],
            emits: ["update:modelValue"],
            template:
              '<input data-testid="date-picker" :value="modelValue || \'\'" @input="$emit(\'update:modelValue\', $event.target.value)" />',
          },
        },
      },
    });
    await flushPromises();

    await wrapper.get(".import-button").trigger("click");
    await flushPromises();

    const upload = wrapper.findComponent(ElUpload);
    const file = new File(["xlsx"], "supplier.xlsx") as UploadFile["raw"];
    upload.props("onChange")!({ raw: file, name: "supplier.xlsx", status: "ready", uid: 1 } as UploadFile, []);
    await flushPromises();

    const parseBtn = wrapper.findAll("button").find((b) => b.text().trim() === "解析文件");
    await parseBtn!.trigger("click");
    await flushPromises();

    // 缺少价格与有效期时可导入行为 0，确认导入按钮禁用
    expect(wrapper.text()).toContain("0 / 1 行可导入");
    expect(wrapper.text()).toContain("缺少价格；缺少有效期");
    const confirmBefore = wrapper.findAll("button").find((b) => b.text().includes("确认导入"));
    expect(confirmBefore!.attributes("disabled")).toBeDefined();

    // 填写价格并选择未来有效日期后可提交
    await wrapper.get('input[data-field="import-row-price"]').setValue("380.50");
    await wrapper.get('[data-testid="date-picker"]').setValue("2099-12-31");
    await flushPromises();

    expect(wrapper.text()).toContain("1 / 1 行可导入");
    const confirmAfter = wrapper.findAll("button").find((b) => b.text().includes("确认导入"));
    expect(confirmAfter!.attributes("disabled")).toBeUndefined();
    await confirmAfter!.trigger("click");
    await flushPromises();

    expect(importProducts).toHaveBeenCalledWith([
      expect.objectContaining({
        row_no: 2,
        name: "供应商大理石",
        price: "380.50",
        valid_until: "2099-12-31",
      }),
    ], "supplier.xlsx");
  });

  it("handles invalid preview validity raw values without misdisplaying and strips stale price errors when image fails", async () => {
    const identity = useIdentityStore();
    vi.spyOn(identity, "hasPermission").mockImplementation(
      (code: string) => code === "material:own:write",
    );
    vi.mocked(identity.hasAnyPermission).mockImplementation(
      (...codes: string[]) => codes.includes("material:own:write"),
    );

    previewProductImport.mockResolvedValue({
      file_name: "invalid_dates.xlsx",
      sheet_name: "物料清单",
      total: 2,
      skipped: [],
      rows: [
        {
          row_no: 2,
          source_code: "ST.01",
          section: "石材（ST）",
          name: "异常日期产品",
          model: null,
          usage: null,
          brand_name: "示例品牌",
          spec: null,
          price: "200.00",
          valid_until: "2027-02-30",
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          error: "有效期不是合法日期",
        },
        {
          row_no: 3,
          source_code: "ST.02",
          section: "石材（ST）",
          name: "坏图缺价产品",
          model: null,
          usage: null,
          brand_name: "示例品牌",
          spec: null,
          price: null,
          valid_until: "2099-12-31",
          is_delivery_standard: null,
          is_centralized: null,
          remark: null,
          error: "缺少价格；图片处理失败：格式损坏",
        },
      ],
    });
    importProducts.mockResolvedValue({
      total: 1,
      created: 1,
      failed: 0,
      results: [{ row_no: 2, status: "created", product_id: "p-fixed", code: "prod_FIX" }],
    });

    const wrapper = mount(ProductList, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: {
            props: ["modelValue"],
            template: "<div v-if=\"modelValue\"><slot /><slot name=\"footer\" /></div>",
          },
          ElDatePicker: {
            inheritAttrs: false,
            props: ["modelValue", "placeholder"],
            emits: ["update:modelValue"],
            template:
              '<input data-testid="date-picker" :placeholder="placeholder" :value="modelValue || \'\'" @input="$emit(\'update:modelValue\', $event.target.value)" />',
          },
        },
      },
    });
    await flushPromises();

    await wrapper.get(".import-button").trigger("click");
    await flushPromises();

    const upload = wrapper.findComponent(ElUpload);
    const file = new File(["xlsx"], "invalid_dates.xlsx") as UploadFile["raw"];
    upload.props("onChange")!({ raw: file, name: "invalid_dates.xlsx", status: "ready", uid: 1 } as UploadFile, []);
    await flushPromises();

    const parseBtn = wrapper.findAll("button").find((b) => b.text().trim() === "解析文件");
    await parseBtn!.trigger("click");
    await flushPromises();

    // 第一行非法日期不会原样塞进日期选择器，展示原值提示并阻止导入
    const pickers = wrapper.findAll('[data-testid="date-picker"]');
    expect((pickers[0].element as HTMLInputElement).value).toBe("");
    expect(pickers[0].attributes("placeholder")).toContain("原值无效：2027-02-30");
    expect(wrapper.text()).toContain("有效期格式无效（原值：2027-02-30）");
    expect(wrapper.text()).toContain("0 / 2 行可导入");

    // 补全第二行价格后，仅保留图片处理失败错误，不再残留旧的“缺少价格”
    const priceInputs = wrapper.findAll('input[data-field="import-row-price"]');
    await priceInputs[1].setValue("150.00");
    await flushPromises();
    expect(wrapper.text()).toContain("图片处理失败：格式损坏");
    expect(wrapper.text()).not.toContain("缺少价格");

    // 为第一行重选合法日期后，第一行变为可导入并正常提交
    await pickers[0].setValue("2099-12-31");
    await flushPromises();
    expect(wrapper.text()).toContain("1 / 2 行可导入");
    expect(wrapper.text()).not.toContain("有效期格式无效（原值：2027-02-30）");

    const confirmBtn = wrapper.findAll("button").find((b) => b.text().includes("确认导入"));
    await confirmBtn!.trigger("click");
    await flushPromises();
    expect(importProducts).toHaveBeenCalledWith([
      expect.objectContaining({
        row_no: 2,
        name: "异常日期产品",
        price: "200.00",
        valid_until: "2099-12-31",
      }),
    ], "invalid_dates.xlsx");
  });

  describe("approval tabs", () => {
    function product(overrides: Record<string, unknown>) {
      return {
        code: "code",
        category_id: "fridge",
        brand_id: "brand",
        description: null,
        is_delivery_standard: null,
        is_centralized: null,
        remark: null,
        price: "¥10.00",
        specs: "标准",
        created_at: "2026-07-30T10:00:00Z",
        updated_at: "2026-07-31T12:30:00Z",
        status: "discontinued",
        approval_status: "approved",
        import_batch_id: null,
        latest_approval_batch_id: null,
        latest_reject_reason: null,
        tags: [],
        ...overrides,
      };
    }

    beforeEach(() => {
      listProducts.mockResolvedValue({
        products: [
          product({ id: "p-active", name: "上架产品", status: "active" }),
          product({ id: "p-off", name: "下架产品" }),
          product({ id: "p-draft", name: "草稿产品", approval_status: "draft", import_batch_id: "imp-1" }),
          product({ id: "p-draft-2", name: "手工草稿", approval_status: "draft" }),
          product({ id: "p-pending", name: "审核中产品", approval_status: "pending" }),
        ],
      });
      listApprovalBatches.mockImplementation(async (params: { status: string }) => ({
        items: [],
        total: params.status === "pending" ? 3 : 1,
        page: 1,
        page_size: 1,
      }));
      listImportBatches.mockResolvedValue([{
        id: "imp-1",
        batch_no: "IMP-20261204-ABC123",
        source_filename: "清单.xlsx",
        source_party_id: null,
        source_party_name: null,
        imported_count: 2,
        draft_count: 1,
        created_by_name: "运营",
        created_at: "2026-12-04T02:00:00Z",
      }]);
    });

    function tabButton(wrapper: ReturnType<typeof mount>, key: string) {
      return wrapper.get(`[data-field="product-tabs"] [data-tab="${key}"]`);
    }

    it("splits products into tabs and shows counts from products and batches", async () => {
      const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
      await flushPromises();

      expect(tabButton(wrapper, "active").text()).toContain("已上架");
      expect(tabButton(wrapper, "active").get(".tab-count").text()).toBe("1");
      expect(tabButton(wrapper, "draft").get(".tab-count").text()).toBe("2");
      expect(tabButton(wrapper, "pending").get(".tab-count").text()).toBe("3");
      expect(tabButton(wrapper, "rejected").get(".tab-count").text()).toBe("1");
      expect(tabButton(wrapper, "discontinued").get(".tab-count").text()).toBe("1");

      expect(wrapper.text()).toContain("上架产品");
      expect(wrapper.text()).not.toContain("下架产品");
      expect(wrapper.text()).not.toContain("草稿产品");
      expect(wrapper.text()).not.toContain("审核中产品");

      await tabButton(wrapper, "discontinued").trigger("click");
      await flushPromises();
      expect(wrapper.text()).toContain("下架产品");
      expect(wrapper.text()).not.toContain("上架产品");
    });

    const detailStubs = {
      teleport: true,
      ElDrawer: {
        props: ["modelValue", "title"],
        template: "<div v-if=\"modelValue\" data-testid=\"drawer\"><h3>{{ title }}</h3><slot /><slot name=\"footer\" /></div>",
      },
      ElDialog: {
        props: ["modelValue"],
        template: "<div v-if=\"modelValue\"><slot /><slot name=\"footer\" /></div>",
      },
      ElDatePicker: {
        inheritAttrs: false,
        props: ["modelValue", "placeholder"],
        emits: ["update:modelValue", "change"],
        template:
          '<input data-testid="inline-date-picker" :placeholder="placeholder" :value="modelValue || \'\'" @input="$emit(\'update:modelValue\', $event.target.value); $emit(\'change\', $event.target.value)" />',
      },
    };

    it("renders draft batches list and submits a whole import batch or manual batch", async () => {
      vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
      submitApprovalBatch.mockResolvedValue({ id: "apr-1", batch_no: "APR-20261204-000001", status: "pending" });
      const wrapper = mount(ProductList, { global: { plugins: [ElementPlus], stubs: detailStubs } });
      await flushPromises();

      await tabButton(wrapper, "draft").trigger("click");
      await flushPromises();
      const panel = wrapper.get('[data-view="batches-draft"]');
      expect(panel.text()).toContain("IMP-20261204-ABC123");
      expect(panel.text()).toContain("清单.xlsx");
      expect(panel.text()).toContain("手工新建草稿");

      // 导入批次（创建时间更新，排在第一行）整批提交走 import_batch_id
      const submitBtns = panel.findAll('[data-action="submit-draft-batch"]');
      expect(submitBtns.length).toBe(2);
      await submitBtns[0].trigger("click");
      await flushPromises();
      expect(submitApprovalBatch).toHaveBeenCalledWith({ import_batch_id: "imp-1" });

      // 手工新建草稿组整批提交走 product_ids
      await submitBtns[1].trigger("click");
      await flushPromises();
      expect(submitApprovalBatch).toHaveBeenCalledWith({ product_ids: ["p-draft-2"] });
    });

    it("opens full draft batch product list, auto-saves inline edits and submits selected drafts", async () => {
      vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
      submitApprovalBatch.mockResolvedValue({ id: "apr-2", batch_no: "APR-20261204-000002", status: "pending" });
      updateProduct.mockImplementation(async (id: string, payload: Record<string, unknown>) => {
        const existing = useMaterialStore().products.find((item) => item.id === id)!;
        return {
          ...existing,
          ...payload,
          price: typeof payload.price === "string" ? `¥${payload.price}` : existing.price,
        };
      });
      const wrapper = mount(ProductList, { global: { plugins: [ElementPlus], stubs: detailStubs } });
      await flushPromises();

      await tabButton(wrapper, "draft").trigger("click");
      await flushPromises();
      await wrapper.get('[data-view="batches-draft"]').findAll('[data-action="batch-detail"]')[0].trigger("click");
      await flushPromises();

      const drawer = wrapper.get('[data-testid="drawer"]');
      const detailView = drawer.get('[data-view="draft-batch-products"]');
      const tableBody = detailView.get(".el-table__body");
      expect(wrapper.find('[data-view="batches-draft"]').exists()).toBe(true);
      expect(drawer.text()).toContain("清单.xlsx");
      expect((tableBody.get('input[data-field="inline-name"]').element as HTMLInputElement).value).toBe("草稿产品");
      expect(tableBody.find('[data-action="save-inline"]').exists()).toBe(false);
      expect(detailView.find('[data-action="save-all-drafts"]').exists()).toBe(false);
      expect(tableBody.find('[data-action="reset-inline"]').exists()).toBe(false);

      // 输入非法价格时，行内提示错误、不发无效请求，且提交审核会被拦住
      await tableBody.get('input[data-field="inline-name"]').setValue("草稿产品-已改名");
      await tableBody.get('input[data-field="inline-model"]').setValue("M-900");
      await tableBody.get('input[data-field="inline-price"]').setValue("-1");
      await tableBody.get('input[data-field="inline-price"]').trigger("blur");
      await flushPromises();
      expect(updateProduct).not.toHaveBeenCalled();
      expect(tableBody.get(".inline-row-error").text()).toContain("价格必须是大于等于 0 的数字");

      await drawer.get('[data-action="submit-draft-batch"]').trigger("click");
      await flushPromises();
      expect(submitApprovalBatch).not.toHaveBeenCalled();
      expect(wrapper.text()).toContain("修改未保存或校验未通过");

      // 修正价格并失焦、选择有效期后，无需点击保存按钮即可自动保存
      await tableBody.get('input[data-field="inline-price"]').setValue("288.50");
      await tableBody.get('input[data-field="inline-price"]').trigger("blur");
      await flushPromises();
      expect(updateProduct).toHaveBeenCalledWith("p-draft", {
        name: "草稿产品-已改名",
        model: "M-900",
        price: "288.50",
      });
      expect(tableBody.find(".inline-row-error").exists()).toBe(false);

      await tableBody.get('[data-testid="inline-date-picker"]').setValue("2099-12-31");
      await flushPromises();
      expect(updateProduct).toHaveBeenLastCalledWith("p-draft", {
        valid_until: "2099-12-31",
      });

      // 勾选产品并点击抽屉底部的提交选中
      const submitSelected = drawer.get('[data-action="submit-selected-drafts"]');
      expect(submitSelected.attributes("disabled")).toBeDefined();
      detailView.findComponent(ElTable).vm.$emit("selection-change", [
        useMaterialStore().products.find((item) => item.id === "p-draft")!,
      ]);
      await flushPromises();
      expect(submitSelected.text()).toContain("提交选中（1）");
      await submitSelected.trigger("click");
      await flushPromises();
      expect(submitApprovalBatch).toHaveBeenCalledWith({ product_ids: ["p-draft"] });

      // 点击抽屉底部关闭按钮关闭抽屉
      const closeBtn = drawer.findAll("button").find((btn) => btn.text().trim() === "关闭");
      await closeBtn!.trigger("click");
      await flushPromises();
      expect(wrapper.find('[data-testid="drawer"]').exists()).toBe(false);
    });

    it("shows product names from submit errors", async () => {
      vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
      const { ApiClientError } = await import("../../api/client");
      submitApprovalBatch.mockRejectedValue(new ApiClientError("部分产品不可提交", 409, {
        detail: {
          code: "PRODUCT_NOT_SUBMITTABLE",
          message: "部分产品不可提交",
          products: [{ product_id: "p-draft", reason: "审核中" }],
        },
      }));
      const wrapper = mount(ProductList, { global: { plugins: [ElementPlus], stubs: detailStubs } });
      await flushPromises();
      await tabButton(wrapper, "draft").trigger("click");
      await flushPromises();
      await wrapper.get('[data-view="batches-draft"]').findAll('[data-action="submit-draft-batch"]')[0].trigger("click");
      await flushPromises();

      expect(wrapper.text()).toContain("部分产品不可提交：草稿产品（审核中）");
    });

    it("hides edit and delete for suppliers on approved products but keeps inline editing in draft batch list", async () => {
      vi.spyOn(useIdentityStore(), "hasPermission").mockImplementation((code: string) => code === "material:own:write");
      vi.mocked(useIdentityStore().hasAnyPermission).mockImplementation(
        (...codes: string[]) => codes.includes("material:own:write"),
      );
      const wrapper = mount(ProductList, { global: { plugins: [ElementPlus], stubs: detailStubs } });
      await flushPromises();

      expect(wrapper.find('[data-action="edit"]').exists()).toBe(false);
      expect(wrapper.find('[data-action="delete"]').exists()).toBe(false);

      await tabButton(wrapper, "draft").trigger("click");
      await flushPromises();
      await wrapper.get('[data-view="batches-draft"]').findAll('[data-action="batch-detail"]')[0].trigger("click");
      await flushPromises();
      const detailView = wrapper.get('[data-view="draft-batch-products"]');
      expect(detailView.find('input[data-field="inline-name"]').exists()).toBe(true);
      expect(detailView.find('[data-action="detail"]').exists()).toBe(false);
      expect(detailView.find('[data-action="edit"]').exists()).toBe(false);
      expect(detailView.findAll('[data-action="delete"]').length).toBe(1);
    });

    it("loads approval batches for the pending tab", async () => {
      const wrapper = mount(ProductList, { global: { plugins: [ElementPlus] } });
      await flushPromises();
      listApprovalBatches.mockClear();
      listApprovalBatches.mockResolvedValue({
        items: [{
          id: "apr-1",
          batch_no: "APR-20261204-000001",
          title: "12 月新品",
          source_kind: "import",
          import_batch_id: "imp-1",
          import_batch_no: "IMP-20261204-ABC123",
          source_party_id: null,
          source_party_name: null,
          workflow_instance_id: "wf-1",
          status: "pending",
          current_node_name: "运营审核",
          current_step_order: 1,
          total_steps: 2,
          counts: { total: 5, pending: 5, approved: 0, rejected: 0, withdrawn: 0 },
          open_rejected_count: 0,
          latest_reject_reason: null,
          applicant_id: "u-1",
          applicant_name: "运营",
          can_withdraw: true,
          submitted_at: "2026-12-04T02:00:00Z",
          completed_at: null,
        }],
        total: 1,
        page: 1,
        page_size: 20,
      });

      await tabButton(wrapper, "pending").trigger("click");
      await flushPromises();

      expect(listApprovalBatches).toHaveBeenCalledWith(expect.objectContaining({ status: "pending", page: 1 }));
      const panel = wrapper.get('[data-view="batches-pending"]');
      expect(panel.text()).toContain("APR-20261204-000001");
      expect(panel.text()).toContain("节点 1/2：运营审核");
      expect(panel.find('[data-action="withdraw-batch"]').exists()).toBe(true);
    });

    it("passes the source filename when importing", async () => {
      const store = useMaterialStore();
      await store.importProducts([], "清单.xlsx").catch(() => undefined);
      expect(importProducts).toHaveBeenCalledWith([], "清单.xlsx");
    });

    it("refreshes draft batches and returns to batch list after deleting the last draft in a batch", async () => {
      listProducts
        .mockResolvedValueOnce({
          products: [
            product({
              id: "d-only",
              name: "唯一导入草稿",
              approval_status: "draft",
              status: "discontinued",
              import_batch_id: "imp-del",
            }),
          ],
        })
        .mockResolvedValueOnce({ products: [] });
      listImportBatches
        .mockResolvedValueOnce([{
          id: "imp-del",
          batch_no: "IMP-20261206-DEL001",
          source_filename: "delete_me.xlsx",
          source_party_id: null,
          source_party_name: null,
          imported_count: 1,
          draft_count: 1,
          created_by_name: "管理员",
          created_at: "2026-12-06T03:00:00Z",
        }])
        .mockResolvedValueOnce([]);
      listSkus.mockResolvedValue([]);
      deleteProduct.mockResolvedValue(undefined);

      const wrapper = mount(ProductList, {
        global: {
          plugins: [ElementPlus],
          stubs: detailStubs,
        },
      });
      await flushPromises();

      await tabButton(wrapper, "draft").trigger("click");
      await flushPromises();
      expect(wrapper.get('[data-view="batches-draft"]').text()).toContain("IMP-20261206-DEL001");

      // 进入该批次完整产品列表并删除最后一条草稿
      await wrapper.get('[data-view="batches-draft"] [data-action="batch-detail"]').trigger("click");
      await flushPromises();
      await wrapper.get('[data-view="draft-batch-products"] [data-action="delete"]').trigger("click");
      await flushPromises();
      const confirmDeleteBtn = wrapper.findAll("button").find((btn) => btn.text().trim() === "确认删除");
      await confirmDeleteBtn!.trigger("click");
      await flushPromises();

      expect(deleteProduct).toHaveBeenCalledWith("d-only");
      expect(listImportBatches).toHaveBeenCalledTimes(2);
      expect(wrapper.find('[data-view="draft-batch-products"]').exists()).toBe(false);
      expect(wrapper.get('[data-view="batches-draft"]').text()).not.toContain("IMP-20261206-DEL001");
      expect(tabButton(wrapper, "draft").get(".tab-count").text()).toBe("0");
    });

    it("disables close-on-press-escape on product and import dialogs", async () => {
      const wrapper = mount(ProductList, {
        global: {
          plugins: [ElementPlus],
          stubs: { teleport: true },
        },
      });
      await flushPromises();

      const dialogs = wrapper.findAllComponents(ElDialog);
      const importDialog = dialogs.find((dialog) => dialog.props("title") === "导入产品");
      const productDialog = dialogs.find((dialog) => dialog.props("title") === "新建产品");
      expect(importDialog?.props("closeOnPressEscape")).toBe(false);
      expect(productDialog?.props("closeOnPressEscape")).toBe(false);
    });
  });
});
