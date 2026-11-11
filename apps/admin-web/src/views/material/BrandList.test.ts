import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BrandList from "./BrandList.vue";

const repositoryMocks = vi.hoisted(() => ({
  listBrands: vi.fn(),
  createBrand: vi.fn(),
  updateBrand: vi.fn(),
  deleteBrand: vi.fn(),
}));

vi.mock("../../material/materialRepository", () => ({
  materialRepository: repositoryMocks,
}));

function mountPage() {
  return mount(BrandList, {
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
}

describe("BrandList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    repositoryMocks.listBrands.mockReset();
    repositoryMocks.createBrand.mockReset();
    repositoryMocks.updateBrand.mockReset();
    repositoryMocks.deleteBrand.mockReset();
    repositoryMocks.listBrands.mockResolvedValue({
      brands: [{
        id: "brand-1",
        code: "brand_seed",
        name: "示例品牌",
        country: "中国",
        description: "品牌说明",
        status: "active",
      }],
    });
    repositoryMocks.createBrand.mockResolvedValue({
      id: "brand-2",
      code: "brand_generated",
      name: "新品牌",
      country: "中国",
      description: null,
      status: "active",
    });
  });

  it("loads brands through the material repository", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(repositoryMocks.listBrands).toHaveBeenCalledOnce();
    expect(wrapper.text()).toContain("示例品牌");
    expect(wrapper.text()).toContain("中国");
    const productLink = wrapper.get('[data-action="view-brand-products"]');
    expect(productLink.text()).toBe("查看产品");
    expect(productLink.attributes("href")).toBe("/supply/materials/products?brand_id=brand-1");
    expect(productLink.attributes("target")).toBe("_blank");
  });

  it("creates a brand without asking for or sending a code", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).not.toContain("品牌 Code");
    await wrapper.get('input[placeholder="如：马可波罗"]').setValue("新品牌");
    await wrapper.get('input[placeholder="如：中国"]').setValue("中国");
    const createButton = wrapper.findAll("button")
      .find((button) => button.text().trim() === "创建");
    expect(createButton).toBeDefined();
    await createButton?.trigger("click");
    await flushPromises();

    expect(repositoryMocks.createBrand).toHaveBeenCalledWith({
      name: "新品牌",
      country: "中国",
      description: null,
    });
  });
});
