import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DesignAsset, DesignAssetDerivationJob } from "../../api/client";

const clientMocks = vi.hoisted(() => ({
  getDesignAsset: vi.fn(),
  retryDesignAssetDerivationJob: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRoute: () => ({ params: { id: "asset-1" }, path: "/admin/design-assets/asset-1", query: {} }),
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

describe("design asset derivation detail", () => {
  beforeEach(() => {
    clientMocks.getDesignAsset.mockReset().mockResolvedValue(asset);
    clientMocks.retryDesignAssetDerivationJob.mockReset().mockResolvedValue({
      ...failedJob,
      status: "queued",
      current_stage: "queued",
      retryable: false,
      error_code: null,
      error_message: null,
    });
  });

  it("shows derivation evidence and explicitly retries a failed job", async () => {
    const wrapper = mount(DesignAssetDetail, {
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("派生产物证据");
    expect(wrapper.text()).toContain("自动检查报告");
    expect(wrapper.text()).toContain("DERIVATION_TIMEOUT");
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
});
