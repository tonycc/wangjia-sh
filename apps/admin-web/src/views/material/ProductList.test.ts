import { createPinia, setActivePinia } from "pinia";
import ElementPlus, { ElCascader, ElSelect, ElTable, ElUpload, type UploadFile } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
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
  },
}));

describe("ProductList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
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
        usage: "电梯门套线",
        remark: null,
        is_delivery_standard: true,
        is_centralized: true,
        temp_image_key: null,
      },
    ]);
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
        usage: "客厅",
        remark: null,
        is_delivery_standard: true,
        is_centralized: false,
        temp_image_key: "tenants/t1/materials/temp_imports/b1/img1.png",
      },
    ]);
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
});
