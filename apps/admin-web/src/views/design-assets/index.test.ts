import ElementPlus, { ElSelect } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DesignAsset } from "../../api/client";

const routerPush = vi.fn();
const clientMocks = vi.hoisted(() => ({
  completeDesignAssetSourceUpload: vi.fn(),
  createDesignAsset: vi.fn(),
  createDesignAssetSourceUploadIntent: vi.fn(),
  deleteDesignAsset: vi.fn(),
  getDesignAssetSemanticCategories: vi.fn(),
  listDesignAssets: vi.fn(),
  uploadDesignAssetSourceFile: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push: routerPush }),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({ hasPermission: () => true }),
}));

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    ...clientMocks,
    getErrorMessage: (error: unknown) => (error instanceof Error ? error.message : "error"),
  };
});

import DesignAssetList from "./index.vue";

const createdAsset = {
  id: "asset-1",
  code: "DA-0123456789ABCDEF0123456789ABCDEF",
  name: "休闲椅",
  semantic_category: "chair",
  asset_kind: "furniture",
  status: "draft",
  quality_status: "pending",
  license_status: "unverified",
  layout_ready: false,
  resolver_ready: false,
  source_ready: false,
  catalog_ready: false,
  mobile_ready: false,
  ai_ready: false,
  derivation_status: "not_started",
  missing_purposes: [],
  updated_at: "2026-08-14T00:00:00Z",
  version: {
    id: "version-1",
  },
} as unknown as DesignAsset;

function mountPage() {
  return mount(DesignAssetList, {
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

describe("DesignAssetList", () => {
  beforeEach(() => {
    routerPush.mockReset();
    for (const mock of Object.values(clientMocks)) mock.mockReset();
    clientMocks.listDesignAssets.mockResolvedValue([]);
    clientMocks.getDesignAssetSemanticCategories.mockResolvedValue({
      schema_version: "design-asset-semantic-categories-v2",
      layout_categories: ["sofa", "chair"],
      categories: [
        {
          code: "sofa",
          label: "沙发",
          layout_category: "sofa",
          aliases: [],
          enabled: true,
          custom: false,
        },
        {
          code: "chair",
          label: "椅子",
          layout_category: "chair",
          aliases: [],
          enabled: true,
          custom: false,
        },
      ],
    });
    clientMocks.createDesignAsset.mockResolvedValue(createdAsset);
    clientMocks.createDesignAssetSourceUploadIntent.mockResolvedValue({
      id: "intent-1",
      status: "pending",
      upload_url: "https://uploads.example.com/source.obj",
      object_path: "source-staging/source.obj",
      required_headers: { "Content-Type": "model/obj" },
      expires_at: "2026-08-14T00:15:00Z",
    });
    clientMocks.uploadDesignAssetSourceFile.mockResolvedValue(undefined);
    clientMocks.completeDesignAssetSourceUpload.mockResolvedValue({
      ...createdAsset,
      source_ready: true,
      derivation_status: "queued",
    });
  });

  it("uses the controlled category catalog and sends no code or dimensions", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(clientMocks.getDesignAssetSemanticCategories).toHaveBeenCalledOnce();
    expect(wrapper.text()).toContain("资产编码由系统自动生成");
    expect(wrapper.text()).toContain("长、宽、高将在源模型转换后自动识别");

    await wrapper.get('input[placeholder="请输入资产名称"]').setValue("休闲椅");
    wrapper
      .findAllComponents(ElSelect)
      .find((s) => s.attributes("data-field") === "semantic-category")
      ?.vm.$emit("update:modelValue", "chair");
    const sourceInput = wrapper.get('input[type="file"]');
    const sourceFile = new File([
      "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
    ], "chair.obj", {
      type: "model/obj",
    });
    Object.defineProperty(sourceInput.element, "files", { value: [sourceFile] });
    await sourceInput.trigger("change");
    await flushPromises();

    await vi.waitFor(() => {
      expect(wrapper.findAll("button")
        .find((button) => button.text().trim() === "创建并上传")).toBeDefined();
    });
    const submit = wrapper.findAll("button")
      .find((button) => button.text().trim() === "创建并上传");
    expect(submit).toBeDefined();
    await submit?.trigger("click");
    await vi.waitFor(() => {
      expect(clientMocks.createDesignAsset).toHaveBeenCalledOnce();
    });
    await flushPromises();

    expect(clientMocks.createDesignAsset).toHaveBeenCalledWith({
      name: "休闲椅",
      semantic_category: "chair",
    });
    expect(clientMocks.createDesignAssetSourceUploadIntent).toHaveBeenCalledWith(
      "asset-1",
      "version-1",
      expect.objectContaining({
        file_name: "chair.obj",
        mime_type: "model/obj",
      }),
    );
    expect(routerPush).toHaveBeenCalledWith("/admin/design-assets/asset-1");
  });

  it("shows a damaged ZIP error before creating a draft or uploading", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[placeholder="请输入资产名称"]').setValue("休闲椅");
    wrapper
      .findAllComponents(ElSelect)
      .find((s) => s.attributes("data-field") === "semantic-category")
      ?.vm.$emit("update:modelValue", "chair");
    const sourceInput = wrapper.get('input[type="file"]');
    const sourceFile = new File(["not-a-zip"], "chair.zip", {
      type: "application/zip",
    });
    Object.defineProperty(sourceInput.element, "files", { value: [sourceFile] });
    await sourceInput.trigger("change");
    await flushPromises();

    expect(wrapper.text()).toContain("ZIP 文件结构无效");
    const submit = wrapper.findAll("button")
      .find((button) => button.text().trim() === "创建并上传");
    await submit?.trigger("click");
    await vi.waitFor(() => {
      expect(wrapper.findAll("button")
        .find((button) => button.text().trim() === "创建并上传")).toBeDefined();
    });

    expect(clientMocks.createDesignAsset).not.toHaveBeenCalled();
    expect(clientMocks.createDesignAssetSourceUploadIntent).not.toHaveBeenCalled();
    expect(clientMocks.uploadDesignAssetSourceFile).not.toHaveBeenCalled();
  });

  it("shows awaiting_review derivations as completed", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([
      {
        ...createdAsset,
        status: "active",
        quality_status: "passed",
        source_ready: true,
        catalog_ready: true,
        mobile_ready: true,
        ai_ready: true,
        derivation_status: "awaiting_review",
      },
    ]);

    const wrapper = mountPage();
    await flushPromises();

    expect(
      wrapper.findAll(".status-tag.success").some((item) => item.text() === "已完成"),
    ).toBe(true);
  });

  it("sorts by updated_at descending and renders new columns", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([
      { ...createdAsset, id: "asset-old", name: "旧资产", updated_at: "2026-08-10T00:00:00Z" },
      { ...createdAsset, id: "asset-new", name: "新资产", updated_at: "2026-08-20T00:00:00Z" },
    ]);

    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("更新时间");
    expect(wrapper.text()).toContain("按更新时间倒序");
    const names = wrapper.findAll(".asset-name").map((item) => item.text());
    expect(names).toEqual(["新资产", "旧资产"]);
  });

  it("distinguishes filtered empty state and offers filter reset", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([createdAsset]);

    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[placeholder="搜索名称或编码，回车查询"]').setValue("不存在的资产");

    expect(wrapper.text()).toContain("没有找到匹配当前筛选条件的设计资产");
    expect(wrapper.text()).toContain("筛选结果 0 条 · 全部资产 1 条");

    const reset = wrapper.findAll("button")
      .find((button) => button.text().trim() === "清空筛选条件");
    expect(reset).toBeDefined();
    await reset?.trigger("click");

    expect(wrapper.text()).toContain("休闲椅");
    expect(wrapper.text()).toContain("共 1 条");
  });

  it("filters by derivation status groups", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([
      { ...createdAsset, id: "a1", name: "排队中", derivation_status: "queued" },
      { ...createdAsset, id: "a2", name: "转换中", derivation_status: "deriving" },
      { ...createdAsset, id: "a3", name: "已完成", derivation_status: "awaiting_review" },
      { ...createdAsset, id: "a4", name: "失败项", derivation_status: "failed" },
    ]);

    const wrapper = mountPage();
    await flushPromises();

    wrapper.findAllComponents(ElSelect)[1].vm.$emit("update:modelValue", "in_progress");
    await flushPromises();
    expect(wrapper.text()).toContain("排队中");
    expect(wrapper.text()).toContain("转换中");
    expect(wrapper.text()).not.toContain("已完成");

    wrapper.findAllComponents(ElSelect)[1].vm.$emit("update:modelValue", "failed");
    await flushPromises();
    expect(wrapper.text()).toContain("失败项");
    expect(wrapper.text()).not.toContain("排队中");

    expect(wrapper.text()).toContain("派生失败，可在详情页重新派生");
  });
});
