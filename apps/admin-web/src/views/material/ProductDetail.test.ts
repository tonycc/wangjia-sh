import { createPinia, setActivePinia } from "pinia";
import ElementPlus, { ElImage, ElUpload, type UploadFile } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductDetail from "./ProductDetail.vue";
import { useIdentityStore } from "../../stores/identity";
import { useMaterialStore } from "../../stores/material";
import { materialRepository } from "../../material/materialRepository";

const listSkus = vi.hoisted(() => vi.fn());
const uploadProductImage = vi.hoisted(() => vi.fn());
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
    uploadProductImage,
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

function asUploadFile(file: File): UploadFile {
  return { name: file.name, status: "ready", uid: 1, raw: Object.assign(file, { uid: 1 }) };
}

describe("ProductDetail", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.spyOn(useIdentityStore(), "hasAnyPermission").mockImplementation(
      (...codes: string[]) => codes.includes("material:write"),
    );
    uploadProductImage.mockReset();
    listSkus.mockReset();
    listSkus.mockResolvedValue(singleSkuList);
  });

  it("shows an empty main image without a write action for read-only users", async () => {
    vi.mocked(useIdentityStore().hasAnyPermission).mockReturnValue(false);
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.text()).toContain("暂无产品图片");
    expect(wrapper.findComponent(ElUpload).exists()).toBe(false);
    expect(wrapper.text()).not.toContain("上传主图");
  });

  it("uploads a main image and updates detail and cached list data", async () => {
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    const store = useMaterialStore();
    store.products = [{ ...store.currentProduct! }];
    const updated = { ...store.currentProduct!, image_url: "https://images.example.com/new.webp" };
    uploadProductImage.mockResolvedValue(updated);
    const file = new File(["image"], "main.webp", { type: "image/webp" });
    const uploadFile = asUploadFile(file);

    wrapper.getComponent(ElUpload).props("onChange")!(uploadFile, [uploadFile]);
    await flushPromises();

    expect(uploadProductImage).toHaveBeenCalledWith("product-faucet", file);
    expect(wrapper.getComponent(ElImage).props("src")).toBe(updated.image_url);
    expect(wrapper.text()).toContain("替换主图");
    expect(store.products[0]?.image_url).toBe(updated.image_url);
  });

  it("keeps the previous main image after a failed replacement and supports retry", async () => {
    const original = await materialRepository.getProduct("product-faucet");
    vi.mocked(materialRepository.getProduct).mockResolvedValueOnce({
      ...original, image_url: "https://images.example.com/old.png",
    });
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    uploadProductImage.mockRejectedValueOnce(new Error("图片存储暂不可用"));
    const file = asUploadFile(new File(["image"], "main.png", { type: "image/png" }));

    wrapper.getComponent(ElUpload).props("onChange")!(file, [file]);
    await flushPromises();

    expect(wrapper.text()).toContain("产品主图上传失败：图片存储暂不可用");
    expect(wrapper.getComponent(ElImage).props("src")).toBe("https://images.example.com/old.png");
    expect(wrapper.getComponent(ElUpload).props("disabled")).toBe(false);

    uploadProductImage.mockResolvedValueOnce({ ...original, image_url: "https://images.example.com/new.png" });
    wrapper.getComponent(ElUpload).props("onChange")!(file, [file]);
    await flushPromises();
    expect(wrapper.getComponent(ElImage).props("src")).toBe("https://images.example.com/new.png");
    expect(wrapper.text()).not.toContain("产品主图上传失败");
  });

  it.each([
    ["image/gif", 100, "仅支持 PNG、JPEG 或 WebP"],
    ["image/png", 10 * 1024 * 1024 + 1, "不能超过 10 MB"],
  ])("rejects unsupported image input before uploading (%s, %d bytes)", async (type, size, message) => {
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    const file = new File(["image"], "main.png", { type });
    Object.defineProperty(file, "size", { value: size });
    const uploadFile = asUploadFile(file);

    wrapper.getComponent(ElUpload).props("onChange")!(uploadFile, [uploadFile]);
    await flushPromises();

    expect(wrapper.text()).toContain(message);
    expect(uploadProductImage).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("暂无产品图片");
  });

  it("disables upload and ignores duplicate changes while a request is pending", async () => {
    const wrapper = mount(ProductDetail, { global: { plugins: [ElementPlus] } });
    await flushPromises();
    let finish!: (value: NonNullable<ReturnType<typeof useMaterialStore>["currentProduct"]>) => void;
    uploadProductImage.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const file = asUploadFile(new File(["image"], "main.jpg", { type: "image/jpeg" }));
    const onChange = wrapper.getComponent(ElUpload).props("onChange")!;

    onChange(file, [file]);
    onChange(file, [file]);
    await flushPromises();
    expect(wrapper.getComponent(ElUpload).props("disabled")).toBe(true);
    expect(uploadProductImage).toHaveBeenCalledOnce();

    finish({ ...useMaterialStore().currentProduct!, image_url: "https://images.example.com/main.jpg" });
    await flushPromises();
    expect(wrapper.getComponent(ElUpload).props("disabled")).toBe(false);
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
