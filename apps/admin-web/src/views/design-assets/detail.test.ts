import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DesignAsset, DesignAssetDerivationJob } from "../../api/client";

const routeMock = vi.hoisted(() => ({
  params: { id: "asset-1" },
  path: "/admin/design-assets/asset-1",
  query: {} as Record<string, string>,
}));
const clientMocks = vi.hoisted(() => ({
  getDesignAsset: vi.fn(),
  retryDesignAssetDerivationJob: vi.fn(),
  reviewDesignAsset: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRoute: () => routeMock,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({ hasPermission: () => true }),
}));

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    getDesignAsset: clientMocks.getDesignAsset,
    getErrorMessage: (error: unknown) => (error instanceof Error ? error.message : "error"),
    retryDesignAssetDerivationJob: clientMocks.retryDesignAssetDerivationJob,
    reviewDesignAsset: clientMocks.reviewDesignAsset,
  };
});

import DesignAssetDetail from "./detail.vue";

const failedJob: DesignAssetDerivationJob = {
  id: "job-1",
  status: "failed",
  current_stage: "failed",
  source_content_hash: "a".repeat(64),
  profile_version: "design-model-derivation-v1",
  profile_hash: "b".repeat(64),
  attempt_count: 1,
  max_attempts: 3,
  retryable: true,
  error_code: "DERIVATION_TIMEOUT",
  error_message: "模型转换超时",
  created_at: "2026-08-14T08:00:00Z",
  updated_at: "2026-08-14T08:05:00Z",
};

const asset: DesignAsset = {
  id: "asset-1",
  code: "CHAIR-001",
  name: "测试椅子",
  semantic_category: "chair",
  asset_kind: "model",
  status: "draft",
  working_content_version: "v1",
  projected_version_id: "version-1",
  quality_status: "pending",
  license_status: "verified",
  layout_ready: false,
  resolver_ready: false,
  source_ready: true,
  catalog_ready: false,
  mobile_ready: false,
  ai_ready: false,
  derivation_status: "failed",
  missing_purposes: [],
  updated_at: "2026-08-14T08:05:00Z",
  version: {
    id: "version-1",
    content_version: "v1",
    status: "draft",
    license_status: "verified",
    quality_status: "pending",
    default_orientation_deg: 0,
    source: {
      file_name: "chair.fbx",
      format: "fbx",
      mime_type: "application/octet-stream",
      object_path: "design-assets/tenant/asset-1/version-1/source/source.fbx",
      content_hash: "a".repeat(64),
      byte_size: 1024,
    },
    lods: [],
    derivation_jobs: [failedJob],
    artifacts: [
      {
        id: "artifact-1",
        derivation_job_id: "job-1",
        purpose: "preview_lod1",
        variant: "default",
        format: "glb",
        mime_type: "model/gltf-binary",
        object_path: "design-assets/tenant/asset-1/version-1/preview-lod1/model.glb",
        content_hash: "c".repeat(64),
        byte_size: 2048,
        triangle_count: 1200,
        draw_call_count: 2,
        max_texture_edge_px: 512,
        profile_version: "design-model-derivation-v1",
        profile_hash: "b".repeat(64),
        quality_status: "passed",
        created_at: "2026-08-14T08:04:00Z",
      },
    ],
    validation_reports: [
      {
        id: "report-1",
        derivation_job_id: "job-1",
        report_key: "retry-evidence:1",
        scope: "job",
        status: "failed",
        profile_version: "design-model-derivation-v1",
        profile_hash: "b".repeat(64),
        issues: [{ code: "DERIVATION_TIMEOUT", message: "模型转换超时" }],
        metrics: { attempt_count: 1 },
        report_hash: "d".repeat(64),
        created_at: "2026-08-14T08:05:00Z",
      },
    ],
    missing_purposes: [],
    created_at: "2026-08-14T08:00:00Z",
    updated_at: "2026-08-14T08:05:00Z",
  },
};

const reviewableAsset: DesignAsset = {
  ...asset,
  catalog_ready: true,
  mobile_ready: true,
  ai_ready: true,
  derivation_status: "awaiting_review",
  version: {
    ...asset.version!,
    width_mm: 620,
    depth_mm: 680,
    height_mm: 840,
    derivation_jobs: [
      {
        ...failedJob,
        status: "awaiting_review",
        current_stage: "awaiting_review",
        attempt_count: 2,
        retryable: false,
        error_code: null,
        error_message: null,
      },
    ],
    artifacts: [
      {
        ...asset.version!.artifacts[0],
        preview_url: "https://assets.test/preview-lod1.glb?expires=600",
      },
      {
        ...asset.version!.artifacts[0],
        id: "artifact-2",
        purpose: "preview_lod2",
        object_path: "design-assets/preview-lod2.glb",
        preview_url: "https://assets.test/preview-lod2.glb?expires=600",
      },
      {
        ...asset.version!.artifacts[0],
        id: "artifact-3",
        purpose: "plan_2d",
        format: "webp",
        mime_type: "image/webp",
        object_path: "design-assets/plan-2d.webp",
        preview_url: "https://assets.test/plan-2d.webp?expires=600",
        triangle_count: null,
        draw_call_count: null,
        max_texture_edge_px: null,
        max_image_edge_px: 1024,
      },
      {
        ...asset.version!.artifacts[0],
        id: "artifact-4",
        purpose: "appearance_ref",
        variant: "iso",
        format: "webp",
        mime_type: "image/webp",
        object_path: "design-assets/appearance-iso.webp",
        preview_url: "https://assets.test/appearance-iso.webp?expires=600",
        triangle_count: null,
        draw_call_count: null,
        max_texture_edge_px: null,
        max_image_edge_px: 768,
      },
    ],
    validation_reports: [
      {
        ...asset.version!.validation_reports[0],
        status: "passed",
        issues: [],
      },
    ],
  },
};

function mountDetail() {
  return mount(DesignAssetDetail, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        teleport: true,
        ElDialog: {
          props: ["modelValue", "title"],
          template: `
            <div v-if="modelValue" class="dialog-stub">
              <h2>{{ title }}</h2>
              <slot />
              <slot name="footer" />
            </div>
          `,
        },
        DesignAssetModelViewer: {
          props: ["src", "alt"],
          template: '<div data-testid="model-viewer">{{ src }}</div>',
        },
      },
    },
  });
}

describe("design asset derivation detail", () => {
  beforeEach(() => {
    routeMock.query = {};
    clientMocks.getDesignAsset.mockReset().mockResolvedValue(asset);
    clientMocks.retryDesignAssetDerivationJob.mockReset().mockResolvedValue({
      ...failedJob,
      status: "queued",
      current_stage: "queued",
      retryable: false,
      error_code: null,
      error_message: null,
    });
    clientMocks.reviewDesignAsset.mockReset().mockResolvedValue({
      ...reviewableAsset,
      status: "active",
      quality_status: "passed",
      version: {
        ...reviewableAsset.version!,
        status: "active",
        quality_status: "passed",
      },
    });
  });

  it("keeps diagnostics collapsed and explicitly retries a failed job", async () => {
    const wrapper = mountDetail();
    await flushPromises();

    expect(wrapper.text()).toContain("资产预览");
    expect(wrapper.text()).toContain("技术信息");
    expect(wrapper.text()).toContain("派生产物指标");
    expect(wrapper.text()).toContain("自动检查报告");
    const retryButton = wrapper.find('[data-action="retry-derivation"]');
    expect(retryButton.exists()).toBe(true);

    await retryButton.trigger("click");
    await flushPromises();

    expect(clientMocks.retryDesignAssetDerivationJob).toHaveBeenCalledWith(
      "asset-1",
      "version-1",
      "job-1",
    );
    expect(wrapper.text()).toContain("失败任务已重新排队");
  });

  it("shows the concrete source upload failure reason from the create flow", async () => {
    routeMock.query = {
      sourceUpload: "failed",
      sourceUploadReason: "ZIP 中必须且只能包含一个 FBX 或 OBJ",
    };

    const wrapper = mountDetail();
    await flushPromises();

    expect(wrapper.text()).toContain("ZIP 中必须且只能包含一个 FBX 或 OBJ");
    expect(wrapper.text()).toContain("请在本页重新选择文件上传");
  });

  it("previews derived assets and requires an explicit review acknowledgement", async () => {
    clientMocks.getDesignAsset.mockResolvedValue(reviewableAsset);
    const wrapper = mountDetail();
    await flushPromises();

    expect(wrapper.text()).toContain("3D 标准预览");
    expect(wrapper.text()).toContain("自动派生完成");
    expect(wrapper.get('[data-testid="model-viewer"]').text()).toContain(
      "https://assets.test/preview-lod1.glb?expires=600",
    );
    expect(wrapper.text()).toContain("审核通过并发布");

    await wrapper.get('[data-preview-purpose="plan_2d"]').trigger("click");
    await flushPromises();
    expect(wrapper.get(".asset-image-preview img").attributes("src")).toBe(
      "https://assets.test/plan-2d.webp?expires=600",
    );

    await wrapper.get('[data-action="open-review-pass"]').trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("我已查看当前可用的 3D 预览、2D 平面图和外观参考图");
    await wrapper.get('.el-checkbox input[type="checkbox"]').setValue(true);
    await wrapper.get('[data-action="submit-review"]').trigger("click");
    await flushPromises();

    expect(clientMocks.reviewDesignAsset).toHaveBeenCalledWith(
      "asset-1",
      "version-1",
      { decision: "passed", note: undefined },
    );
    expect(wrapper.text()).toContain("质量审核已通过，当前版本已发布");
  });

  it("does not offer publish approval before the catalog gate is ready", async () => {
    clientMocks.getDesignAsset.mockResolvedValue({
      ...reviewableAsset,
      catalog_ready: false,
    });
    const wrapper = mountDetail();
    await flushPromises();

    expect(wrapper.find('[data-action="open-review-pass"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("等待标准化主模型、尺寸与坐标信息完成自动检查");
  });
});
