import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DesignAsset } from "../../api/client";
import type {
  PlanFurnitureCategoryOption,
  PlanFurnitureItemView,
} from "../../api/planFurniture";

const mocks = vi.hoisted(() => ({
  hasPermission: vi.fn(),
  listDesignAssets: vi.fn(),
  listPlanFurnitureCategories: vi.fn(),
  listPlanFurnitureItems: vi.fn(),
  uploadPlanFurnitureImage: vi.fn(),
  createPlanFurnitureItem: vi.fn(),
  updatePlanFurnitureItem: vi.fn(),
  publishPlanFurnitureItem: vi.fn(),
  retirePlanFurnitureItem: vi.fn(),
  deletePlanFurnitureItem: vi.fn(),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({ hasPermission: mocks.hasPermission }),
}));

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    listDesignAssets: mocks.listDesignAssets,
    getErrorMessage: (error: unknown) => (error instanceof Error ? error.message : "error"),
  };
});

vi.mock("../../api/planFurniture", () => ({
  listPlanFurnitureCategories: mocks.listPlanFurnitureCategories,
  listPlanFurnitureItems: mocks.listPlanFurnitureItems,
  uploadPlanFurnitureImage: mocks.uploadPlanFurnitureImage,
  createPlanFurnitureItem: mocks.createPlanFurnitureItem,
  updatePlanFurnitureItem: mocks.updatePlanFurnitureItem,
  publishPlanFurnitureItem: mocks.publishPlanFurnitureItem,
  retirePlanFurnitureItem: mocks.retirePlanFurnitureItem,
  deletePlanFurnitureItem: mocks.deletePlanFurnitureItem,
}));

import PlanFurnitureIndexView from "./index.vue";

const sampleCategories: PlanFurnitureCategoryOption[] = [
  {
    code: "sofa",
    label: "沙发",
    space_group: "客厅",
    default_width_mm: 2400,
    default_depth_mm: 950,
    default_height_mm: 850,
    design_asset_category: "sofa",
    supports_3d_binding: true,
  },
  {
    code: "soft-decor",
    label: "软装 · 跳过控制图",
    space_group: "客厅",
    default_width_mm: 600,
    default_depth_mm: 600,
    default_height_mm: 1200,
    design_asset_category: null,
    supports_3d_binding: false,
  },
];

const sampleItems: PlanFurnitureItemView[] = [
  {
    id: "pf-1",
    code: "PF-2D001",
    preset_id: "custom:PF-2D001",
    name: "L 型转角沙发",
    semantic_category: "sofa",
    semantic_label: "沙发",
    space_group: "客厅",
    source_kind: "custom",
    has_custom_image: true,
    width_mm: 2800,
    depth_mm: 1750,
    height_mm: 820,
    resize_mode: "proportional",
    design_asset_id: "asset-1",
    linked_asset: {
      id: "asset-1",
      code: "DA-SOFA01",
      name: "意式 L 型沙发",
      semantic_category: "sofa",
      status: "active",
      width_mm: 2800,
      depth_mm: 1750,
      height_mm: 820,
    },
    image_object_path: "plan-furniture/t1/hash.webp",
    image_content_hash: "a".repeat(64),
    image_byte_size: 2048,
    image_width_px: 768,
    image_height_px: 480,
    image_url: "https://assets.test/hash.webp",
    status: "active",
    created_at: "2026-12-13T00:00:00Z",
    updated_at: "2026-12-13T00:00:00Z",
  },
  {
    id: "pf-builtin-1",
    code: "BUILTIN-SOFA",
    preset_id: "sofa-1",
    name: "标准内置沙发",
    semantic_category: "sofa",
    semantic_label: "沙发",
    space_group: "客厅",
    source_kind: "builtin",
    has_custom_image: false,
    width_mm: 2400,
    depth_mm: 950,
    height_mm: 850,
    resize_mode: "proportional",
    design_asset_id: null,
    linked_asset: null,
    image_object_path: null,
    image_content_hash: null,
    image_byte_size: null,
    image_width_px: null,
    image_height_px: null,
    image_url: null,
    status: "active",
    created_at: "2026-12-13T00:00:00Z",
    updated_at: "2026-12-13T00:00:00Z",
  },
];

const sampleAssets = [
  {
    id: "asset-1",
    code: "DA-SOFA01",
    name: "意式 L 型沙发",
    semantic_category: "sofa",
    status: "active",
    version: {
      width_mm: 2800,
      depth_mm: 1750,
      height_mm: 820,
    },
  },
] as unknown as DesignAsset[];

describe("PlanFurnitureIndexView", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.hasPermission.mockReturnValue(true);
    mocks.listPlanFurnitureCategories.mockResolvedValue(sampleCategories);
    mocks.listPlanFurnitureItems.mockResolvedValue(sampleItems);
    mocks.listDesignAssets.mockResolvedValue(sampleAssets);
  });

  it("renders list items and hides write button when permission is absent", async () => {
    mocks.hasPermission.mockReturnValue(false);
    const wrapper = mount(PlanFurnitureIndexView, {
      global: { plugins: [ElementPlus], stubs: { teleport: true } },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("L 型转角沙发");
    expect(wrapper.text()).toContain("DA-SOFA01");
    expect(wrapper.find('[data-testid="open-create-btn"]').exists()).toBe(false);
  });

  it("opens create drawer and keeps resize mode as independent parameter", async () => {
    const wrapper = mount(PlanFurnitureIndexView, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDrawer: {
            props: ["modelValue"],
            template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>',
          },
        },
      },
    });
    await flushPromises();

    await wrapper.get('[data-testid="open-create-btn"]').trigger("click");
    await flushPromises();

    expect(wrapper.find('[data-testid="resize-mode-proportional"]').classes()).toContain("active");
    await wrapper.get('[data-testid="resize-mode-free"]').trigger("click");
    expect(wrapper.find('[data-testid="resize-mode-free"]').classes()).toContain("active");
  });

  it("renders builtin item with SVG vector thumbnail and hides delete button for builtin", async () => {
    const wrapper = mount(PlanFurnitureIndexView, {
      global: { plugins: [ElementPlus], stubs: { teleport: true } },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("标准内置沙发");
    expect(wrapper.find(".thumb-svg").exists()).toBe(true);
    // 只有 custom 行有删除按钮，builtin 行无删除按钮
    expect(wrapper.findAll('[data-testid="delete-item-btn"]')).toHaveLength(1);
  });

  it("paginates items locally and resets to page 1 when filters change", async () => {
    const manyItems: PlanFurnitureItemView[] = Array.from({ length: 25 }, (_, idx) => ({
      ...sampleItems[1]!,
      id: `pf-page-${idx + 1}`,
      code: `BUILTIN-ITEM-${String(idx + 1).padStart(2, "0")}`,
      preset_id: `sofa-${idx + 1}`,
      name: `测试家具 ${String(idx + 1).padStart(2, "0")}`,
    }));
    mocks.listPlanFurnitureItems.mockResolvedValue(manyItems);

    const wrapper = mount(PlanFurnitureIndexView, {
      global: { plugins: [ElementPlus], stubs: { teleport: true } },
    });
    await flushPromises();

    expect(wrapper.find(".el-pagination").exists()).toBe(true);
    expect(wrapper.find(".footer-total").text()).toContain("共 25 条");
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(20);
    expect(wrapper.text()).toContain("测试家具 01");
    expect(wrapper.text()).not.toContain("测试家具 25");

    // 切换到第 2 页
    const pageTwoButton = wrapper
      .findAll(".el-pager .number")
      .find((node) => node.text().trim() === "2");
    expect(pageTwoButton).toBeDefined();
    await pageTwoButton!.trigger("click");
    await flushPromises();

    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(5);
    expect(wrapper.text()).toContain("测试家具 25");
    expect(wrapper.text()).not.toContain("测试家具 01");

    // 修改筛选条件后自动回到第 1 页并展示清空按钮
    const searchInput = wrapper.get('input[placeholder="搜索名称或编码"]');
    await searchInput.setValue("测试家具 01");
    await flushPromises();

    expect(wrapper.find(".footer-total").text()).toContain("筛选结果 1 条 · 全部家具 25 条");
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(1);
    expect(wrapper.text()).toContain("测试家具 01");

    // 点击清空筛选恢复全部 25 条（第 1 页 20 条）
    await wrapper.get('[data-testid="reset-filters-btn"]').trigger("click");
    await flushPromises();

    expect(wrapper.find(".footer-total").text()).toContain("共 25 条");
    expect(wrapper.findAll(".el-table__body tbody tr")).toHaveLength(20);
  });

  it("keeps the thin depth of wall decor when an uploaded image has no size in its name", async () => {
    const builtin = sampleItems[1];
    mocks.listPlanFurnitureItems.mockResolvedValue([
      {
        ...builtin,
        id: "pf-art",
        code: "BUILTIN-WALL-ART",
        preset_id: "wall-art-1",
        name: "装饰画",
        semantic_category: "wall-art",
        semantic_label: "装饰画",
        space_group: "墙面装饰",
        width_mm: 900,
        depth_mm: 40,
        height_mm: 600,
      },
    ]);
    mocks.uploadPlanFurnitureImage.mockResolvedValue({
      image_object_path: "plan-furniture/t1/art.webp",
      image_content_hash: "b".repeat(64),
      image_byte_size: 1024,
      image_width_px: 768,
      image_height_px: 128,
      aspect_ratio: 6,
      trimmed: true,
      has_transparency: true,
      image_url: "https://assets.test/art.webp",
      suggested_name: "",
    });
    mocks.updatePlanFurnitureItem.mockResolvedValue({});
    const wrapper = mount(PlanFurnitureIndexView, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDrawer: {
            props: ["modelValue"],
            template: '<div v-if="modelValue"><slot /><slot name="footer" /></div>',
          },
        },
      },
    });
    await flushPromises();
    await wrapper.findAll("button").find((btn) => btn.text() === "编辑")!.trigger("click");
    await flushPromises();
    const input = wrapper.find('input[type="file"]');
    Object.defineProperty(input.element, "files", { value: [new File(["x"], "art.webp")] });
    await input.trigger("change");
    await flushPromises();
    await wrapper.findAll("button").find((btn) => btn.text().startsWith("保存"))!.trigger("click");
    await flushPromises();
    expect(mocks.updatePlanFurnitureItem).toHaveBeenCalledWith(
      "pf-art",
      expect.objectContaining({ width_mm: 900, depth_mm: 40, image_object_path: "plan-furniture/t1/art.webp" }),
    );
    wrapper.unmount();
  });
});
