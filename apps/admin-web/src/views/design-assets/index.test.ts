import ElementPlus, { ElButton, ElPopover, ElSelect } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DesignAsset } from "../../api/client";

const routerPush = vi.fn();
const clientMocks = vi.hoisted(() => ({
  completeDesignAssetSourceUpload: vi.fn(),
  createDesignAsset: vi.fn(),
  createDesignAssetSourceUploadIntent: vi.fn(),
  deleteDesignAsset: vi.fn(),
  getDesignAsset: vi.fn(),
  getDesignAssetSemanticCategories: vi.fn(),
  listDesignAssets: vi.fn(),
  uploadDesignAssetSourceFile: vi.fn(),
  updateDesignAsset: vi.fn(),
  hasPermission: vi.fn(),
  listStyleTemplateOptions: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRouter: () => ({ push: routerPush }),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({ hasPermission: clientMocks.hasPermission }),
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
  applicable_room_type_codes: ["dining"],
  classification_editable: true,
  room_scope_editable: true,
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
  style_template_ids: [],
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
        RouterLink: { template: "<a><slot /></a>" },
        teleport: true,
        DesignAssetModelViewer: {
          props: ["src", "alt"],
          template: '<div data-testid="list-model-viewer">{{ src }}</div>',
        },
        ElPopover: {
          props: ["visible", "placement"],
          emits: ["update:visible"],
          template: `
            <div class="el-popover-stub">
              <span @click="$emit('update:visible', !visible)"><slot name="reference" /></span>
              <div v-if="visible"><slot /></div>
            </div>
          `,
        },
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
    clientMocks.hasPermission.mockReturnValue(true);
    clientMocks.listStyleTemplateOptions.mockResolvedValue([]);
    clientMocks.listDesignAssets.mockResolvedValue([]);
    clientMocks.getDesignAsset.mockResolvedValue(createdAsset);
    clientMocks.getDesignAssetSemanticCategories.mockResolvedValue({
      schema_version: "design-asset-semantic-categories-v2",
      layout_categories: ["sofa", "chair"],
      room_types: [
        { code: "living", label: "客厅" },
        { code: "dining", label: "餐厅" },
      ],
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
          recommended_contexts: [
            {
              room_type_code: "dining",
              room_type_label: "餐厅",
              zone_type_code: null,
              zone_type_label: null,
              priority: 0,
            },
          ],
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

  it("点击资产名称打开模型预览而不跳转详情", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([createdAsset]);
    clientMocks.getDesignAsset.mockResolvedValue({
      ...createdAsset,
      source_ready: true,
      derivation_status: "completed",
      version: {
        ...createdAsset.version,
        artifacts: [{
          id: "artifact-preview",
          derivation_job_id: "job-1",
          purpose: "preview_lod1",
          variant: "default",
          format: "glb",
          mime_type: "model/gltf-binary",
          object_path: "design-assets/preview.glb",
          preview_url: "https://assets.test/preview.glb?expires=600",
          content_hash: "hash-preview",
          byte_size: 2048,
          profile_version: "v1",
          profile_hash: "hash-profile",
          quality_status: "passed",
          created_at: "2026-08-14T00:00:00Z",
        }],
      },
    });

    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="preview"]').trigger("click");
    await flushPromises();

    expect(wrapper.findComponent(ElPopover).props("placement")).toBe("right-start");
    expect(clientMocks.getDesignAsset).toHaveBeenCalledWith("asset-1");
    expect(routerPush).not.toHaveBeenCalled();
    expect(wrapper.get('[data-testid="list-model-viewer"]').text()).toContain(
      "https://assets.test/preview.glb?expires=600",
    );
    expect(wrapper.text()).toContain("3D 模型预览");
  });

  it("在列表编辑资产的可编辑字段", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([createdAsset]);
    clientMocks.listStyleTemplateOptions.mockResolvedValue([
      { id: "style-modern", name: "现代简约" },
      { id: "style-wood", name: "温暖原木" },
    ]);
    clientMocks.updateDesignAsset.mockResolvedValue({
      ...createdAsset,
      name: "新名称",
      semantic_category: "sofa",
      applicable_room_type_codes: ["living"],
      style_template_ids: ["style-modern"],
    });

    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="edit"]').trigger("click");
    await wrapper.get('[data-field="edit-name"] input').setValue("新名称");
    wrapper.findAllComponents(ElSelect)
      .find((select) => select.attributes("data-field") === "edit-semantic-category")
      ?.vm.$emit("update:modelValue", "sofa");
    wrapper.findAllComponents(ElSelect)
      .find((select) => select.attributes("data-field") === "edit-rooms")
      ?.vm.$emit("update:modelValue", ["living"]);
    wrapper.findAllComponents(ElSelect)
      .find((select) => select.attributes("data-field") === "edit-styles")
      ?.vm.$emit("update:modelValue", ["style-modern"]);
    await flushPromises();

    await wrapper.get('[data-action="save-edit"]').trigger("click");
    await flushPromises();

    expect(clientMocks.updateDesignAsset).toHaveBeenCalledWith("asset-1", {
      name: "新名称",
      semantic_category: "sofa",
      applicable_room_type_codes: ["living"],
      style_template_ids: ["style-modern"],
    });
    expect(wrapper.text()).toContain("3D 家具「新名称」已保存");
  });

  it("派生后的列表编辑保留类别锁定但支持适用空间", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([{
      ...createdAsset,
      source_ready: true,
      classification_editable: false,
      room_scope_editable: true,
      style_template_ids: ["style-modern"],
    }]);
    clientMocks.updateDesignAsset.mockResolvedValue({
      ...createdAsset,
      source_ready: true,
      classification_editable: false,
      room_scope_editable: true,
      name: "派生资产新名称",
      style_template_ids: [],
    });

    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="edit"]').trigger("click");
    expect(wrapper.findComponent(ElSelect).exists()).toBe(true);
    const categorySelect = wrapper.findAllComponents(ElSelect)
      .find((select) => select.attributes("data-field") === "edit-semantic-category");
    const roomSelect = wrapper.findAllComponents(ElSelect)
      .find((select) => select.attributes("data-field") === "edit-rooms");
    expect(categorySelect?.props("disabled")).toBe(true);
    expect(roomSelect?.props("disabled")).toBe(false);

    await wrapper.get('[data-field="edit-name"] input').setValue("派生资产新名称");
    roomSelect?.vm.$emit("update:modelValue", ["living"]);
    wrapper.findAllComponents(ElSelect)
      .find((select) => select.attributes("data-field") === "edit-styles")
      ?.vm.$emit("update:modelValue", []);
    await wrapper.get('[data-action="save-edit"]').trigger("click");
    await flushPromises();

    expect(clientMocks.updateDesignAsset).toHaveBeenCalledWith("asset-1", {
      name: "派生资产新名称",
      applicable_room_type_codes: ["living"],
      style_template_ids: [],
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
      applicable_room_type_codes: ["dining"],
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

  it("自动从文件名回填名称，支持创建时绑定风格并勾选继续添加留在弹窗", async () => {
    clientMocks.listStyleTemplateOptions.mockResolvedValueOnce([
      { id: "style-modern", code: "modern", name: "现代简约" },
    ]);
    clientMocks.updateDesignAsset.mockResolvedValueOnce({
      id: "asset-1",
      code: "DA-CHAIR01",
      name: "北欧餐椅",
      semantic_category: "chair",
      applicable_room_type_codes: ["dining"],
      style_template_ids: ["style-modern"],
      status: "draft",
      derivation_status: "queued",
      version: { id: "version-1" },
    });
    const wrapper = mountPage();
    await flushPromises();
    const select = wrapper.findAllComponents(ElSelect)
      .find((s) => s.attributes("data-field") === "semantic-category")!;
    select.vm.$emit("update:modelValue", "chair");
    const styleSelect = wrapper.findAllComponents(ElSelect)
      .find((s) => s.attributes("data-field") === "create-style-templates");
    styleSelect?.vm.$emit("update:modelValue", ["style-modern"]);

    // 名称留空时，选择文件自动回填去扩展名后的名称
    const source = wrapper.get('input[type="file"]');
    Object.defineProperty(source.element, "files", {
      value: [new File(["v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"], "北欧餐椅.obj", { type: "model/obj" })],
      configurable: true,
    });
    await source.trigger("change");
    await flushPromises();
    expect((wrapper.get('input[placeholder="请输入资产名称"]').element as HTMLInputElement).value).toBe("北欧餐椅");

    // 勾选「上传后继续添加」
    const stayCheckbox = wrapper.get('[data-field="stay-after-create"] input[type="checkbox"]');
    await stayCheckbox.setValue(true);

    await vi.waitFor(() =>
      expect(wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")).toBeDefined(),
    );
    await wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")!.trigger("click");
    await flushPromises();
    await vi.waitFor(() => expect(clientMocks.updateDesignAsset).toHaveBeenCalledTimes(1));

    expect(clientMocks.createDesignAsset).toHaveBeenCalledWith({
      name: "北欧餐椅",
      semantic_category: "chair",
      applicable_room_type_codes: ["dining"],
    });
    expect(clientMocks.updateDesignAsset).toHaveBeenCalledWith("asset-1", {
      style_template_ids: ["style-modern"],
    });
    // 留在当前页继续添加，不跳转详情页
    expect(routerPush).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("可继续添加下一个");
    wrapper.unmount();
  });

  it("源模型直传失败时自动清理空草稿并停留在弹窗报错", async () => {
    clientMocks.uploadDesignAssetSourceFile.mockRejectedValueOnce(new Error("网络中断"));
    const wrapper = mountPage();
    await flushPromises();
    const select = wrapper.findAllComponents(ElSelect)
      .find((s) => s.attributes("data-field") === "semantic-category")!;
    select.vm.$emit("update:modelValue", "chair");

    const source = wrapper.get('input[type="file"]');
    Object.defineProperty(source.element, "files", {
      value: [new File(["v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"], "chair.obj", { type: "model/obj" })],
      configurable: true,
    });
    await source.trigger("change");
    await flushPromises();

    await vi.waitFor(() =>
      expect(wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")).toBeDefined(),
    );
    await wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")!.trigger("click");
    await flushPromises();
    await vi.waitFor(() => expect(clientMocks.deleteDesignAsset).toHaveBeenCalledWith("asset-1"));

    expect(clientMocks.createDesignAsset).toHaveBeenCalledTimes(1);
    expect(clientMocks.deleteDesignAsset).toHaveBeenCalledWith("asset-1");
    expect(routerPush).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("网络中断");
    wrapper.unmount();
  });

  it("A25 缺少推荐投影仍能使用完整目录，包括未关联自定义类别", async () => {
    clientMocks.getDesignAssetSemanticCategories.mockResolvedValue({ categories: [
      { code: "custom", label: "自定义物品", layout_category: null, aliases: [], enabled: true, custom: true },
    ] });
    const wrapper = mountPage();
    await flushPromises();
    const select = wrapper.findAllComponents(ElSelect)
      .find((s) => s.attributes("data-field") === "semantic-category")!;
    await select.get(".el-select__wrapper").trigger("click");
    await flushPromises();
    select.vm.$emit("update:modelValue", "custom");
    await wrapper.get('input[placeholder="请输入资产名称"]').setValue("自定义资产");
    const source = wrapper.get('input[type="file"]');
    Object.defineProperty(source.element, "files", { value: [new File([
      "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
    ], "custom.obj", { type: "model/obj" })] });
    await source.trigger("change");
    await vi.waitFor(() => expect(wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")).toBeDefined());
    await wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")!.trigger("click");
    await vi.waitFor(() => expect(clientMocks.createDesignAsset).toHaveBeenCalledWith({
      name: "自定义资产",
      semantic_category: "custom",
      applicable_room_type_codes: [],
    }));
    await flushPromises();
    wrapper.unmount();
  });

  it.each([true, false])("A25 目录失败或失效选择均不能创建资产：目录失败=%s", async (failed) => {
    if (failed) clientMocks.getDesignAssetSemanticCategories.mockRejectedValue(new Error("目录不可用"));
    const wrapper = mountPage();
    await flushPromises();
    await wrapper.get('input[placeholder="请输入资产名称"]').setValue("残留输入");
    wrapper.findAllComponents(ElSelect).find((s) => s.attributes("data-field") === "semantic-category")!
      .vm.$emit("update:modelValue", "removed-category");
    const source = wrapper.get('input[type="file"]');
    Object.defineProperty(source.element, "files", { value: [new File([
      "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
    ], "chair.obj", { type: "model/obj" })] });
    await source.trigger("change");
    await flushPromises();
    await vi.waitFor(() => expect(wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")).toBeDefined());
    const submit = wrapper.findAllComponents(ElButton).find((b) => b.text().trim() === "创建并上传")!;
    expect(submit.props("disabled")).toBe(failed);
    // 即使残留回调越过 disabled，处理函数仍须拒绝。
    submit.vm.$emit("click");
    await flushPromises();
    await vi.waitFor(() => expect(wrapper.findAll("button").find((b) => b.text().trim() === "创建并上传")).toBeDefined());
    expect(clientMocks.createDesignAsset).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain(failed ? "目录尚未加载成功" : "请选择当前目录中可用的物品类别");
    wrapper.unmount();
  });

  it("A25 只读用户没有新建或删除入口", async () => {
    clientMocks.hasPermission.mockReturnValue(false);
    clientMocks.listDesignAssets.mockResolvedValue([createdAsset]);
    const wrapper = mountPage();
    await flushPromises();
    expect(wrapper.find(".create-button").exists()).toBe(false);
    expect(wrapper.find('[data-action="edit"]').exists()).toBe(false);
    expect(wrapper.findAll("button").some((b) => b.text().trim() === "删除")).toBe(false);
    wrapper.unmount();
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

  it("paginates the sorted asset list", async () => {
    clientMocks.listDesignAssets.mockResolvedValue(
      Array.from({ length: 21 }, (_, index) => ({
        ...createdAsset,
        id: `asset-${index}`,
        name: `资产 ${index}`,
        updated_at: `2026-08-${String(index + 1).padStart(2, "0")}T00:00:00Z`,
      })),
    );

    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.find(".design-asset-pagination").exists()).toBe(true);
    expect(wrapper.findAll(".asset-name")).toHaveLength(20);
    expect(wrapper.find(".footer-total").text()).toContain("共 21 条");
    expect(wrapper.text()).not.toContain("资产 0");

    await wrapper.find(".btn-next").trigger("click");
    expect(wrapper.findAll(".asset-name")).toHaveLength(1);
    expect(wrapper.text()).toContain("资产 0");
  });

  it("翻页后资产名称仍可打开模型预览", async () => {
    clientMocks.listDesignAssets.mockResolvedValue(
      Array.from({ length: 21 }, (_, index) => ({
        ...createdAsset,
        id: `asset-${index}`,
        name: `资产 ${index}`,
        updated_at: `2026-08-${String(index + 1).padStart(2, "0")}T00:00:00Z`,
      })),
    );
    clientMocks.getDesignAsset.mockImplementation((id: string) => Promise.resolve({
      ...createdAsset,
      id,
      source_ready: true,
      derivation_status: "completed",
      version: {
        id: `version-${id}`,
        artifacts: [{
          id: `artifact-${id}`,
          derivation_job_id: "job-1",
          purpose: "preview_lod1",
          variant: "default",
          format: "glb",
          mime_type: "model/gltf-binary",
          object_path: `design-assets/${id}.glb`,
          preview_url: `https://assets.test/${id}.glb?expires=600`,
          content_hash: `hash-${id}`,
          byte_size: 2048,
          profile_version: "v1",
          profile_hash: "hash-profile",
          quality_status: "passed",
          created_at: "2026-08-14T00:00:00Z",
        }],
      },
    } as DesignAsset));

    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="preview"]').trigger("click");
    await flushPromises();
    expect(wrapper.get('[data-testid="list-model-viewer"]').text()).toContain("asset-20");

    await wrapper.find(".btn-next").trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="list-model-viewer"]').exists()).toBe(false);

    await wrapper.get('[data-action="preview"]').trigger("click");
    await flushPromises();

    expect(clientMocks.getDesignAsset).toHaveBeenLastCalledWith("asset-0");
    expect(wrapper.get('[data-testid="list-model-viewer"]').text()).toContain("asset-0");
    wrapper.unmount();
  });

  it("distinguishes filtered empty state and offers filter reset", async () => {
    clientMocks.listDesignAssets.mockResolvedValue([createdAsset]);

    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[placeholder="搜索名称或编码，回车查询"]').setValue("不存在的资产");

    expect(wrapper.text()).toContain("没有找到匹配当前筛选条件的 3D 家具");
    expect(wrapper.text()).toContain("筛选结果 0 条 · 全部 3D 家具 1 条");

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
