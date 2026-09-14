import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AdminRenderJobDetail } from "../../api/client";

const clientMocks = vi.hoisted(() => ({
  getAdminRenderJob: vi.fn(),
  retryRenderScene: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRoute: () => ({ params: { id: "job-1" } }),
}));

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    getAdminRenderJob: clientMocks.getAdminRenderJob,
    getErrorMessage: (error: unknown) => (error instanceof Error ? error.message : "error"),
    retryRenderScene: clientMocks.retryRenderScene,
  };
});

import RenderJobDetail from "./detail.vue";

const succeededJob: AdminRenderJobDetail = {
  id: "job-1",
  user_id: "user-1",
  status: "SUCCEEDED",
  completed_scene_count: 1,
  failed_scene_count: 0,
  created_at: "2026-07-28T02:00:00Z",
  updated_at: "2026-07-28T02:02:00Z",
  floor_plan_snapshot: {
    id: "floorplan-1",
    source_plan_id: "plan-1",
    city: "深圳",
    community_name: "云栖花园",
    name: "A 户型",
    area_square_meters: 96,
    room_summary: "3室2厅",
  },
  style_template: {
    id: "style-1",
    code: "modern_minimal",
    name: "现代简约",
    description: "现代简约",
    enabled: true,
    prompt_config: {},
  },
  scenes: [
    {
      id: "scene-1",
      job_id: "job-1",
      room_type: "客厅",
      result_state: "ai_result",
      status: "SUCCEEDED",
      structure_room_id: "room-1",
      assets: [
        {
          id: "asset-a",
          scene_id: "scene-1",
          image_url: "https://assets.test/a.png",
          width: 1024,
          height: 1024,
          status: "selected",
          variant: "ai_primary",
          content_hash: "a".repeat(64),
          provider_request_id: "provider-1",
        },
      ],
    },
  ],
  renderer_config_snapshot: {
    model: { model: "wan2.7-image-pro", protocol: "ali_multimodal" },
    quality_gate: { q2_mode: "enforce", q3_mode: "enforce" },
    recovery: { mode: "execute" },
  },
  execution_details: [
    {
      scene_id: "scene-1",
      selected_asset_id: "asset-a",
      retry_count: 0,
      scene_spec_snapshot: {
        id: "spec-1",
        schema_version: 1,
        revision: 1,
        content_hash: "b".repeat(64),
        spec: {
          camera: { source: "user_override" },
          layout: { items: [{ id: "sofa" }] },
        },
      },
      control_maps: [
        {
          role: "whitebox",
          delivery: "model_input",
          content_hash: "c".repeat(64),
          generation_attempt_id: "attempt-1",
          generation_attempt_no: 1,
          image_url: "https://assets.test/whitebox.png",
          source_asset_ids: ["asset-a"],
        },
      ],
      attempts: [
        {
          id: "attempt-1",
          attempt_type: "generation",
          attempt_no: 1,
          status: "SUCCEEDED",
          model_name: "wan2.7-image-pro",
          duration_ms: 2100,
          provider_request_id: "provider-1",
        },
      ],
      quality_reports: [
        {
          id: "report-1",
          asset_id: "asset-a",
          report_type: "deterministic",
          schema_version: "quality-report-v1",
          policy_version: "quality-v1",
          mode: "hard_gate",
          decision: "PASS",
          input_hash: "d".repeat(64),
          input_hashes: {},
          report_hash: "e".repeat(64),
          rule_versions: {},
          metrics: {},
          issues: [],
        },
      ],
      recovery_decisions: [
        {
          id: "decision-1",
          source_asset_id: "asset-a",
          mode: "execute",
          policy_version: "recovery-v1",
          policy_hash: "f".repeat(64),
          decision_hash: "1".repeat(64),
          action: "ACCEPT_PRIMARY",
          reason_code: "quality_passed",
          decision: {},
          provenance: {},
          quality_report_ids: ["report-1"],
        },
      ],
    },
  ],
};

function mountPage() {
  return mount(RenderJobDetail, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        StructurePreview: true,
      },
    },
  });
}

describe("render job detail", () => {
  beforeEach(() => {
    clientMocks.getAdminRenderJob.mockReset();
    clientMocks.retryRenderScene.mockReset();
    clientMocks.getAdminRenderJob.mockResolvedValue(succeededJob);
    clientMocks.retryRenderScene.mockResolvedValue({
      scene_id: "scene-1",
      status: "PENDING",
      retry_count: 1,
    });
  });

  it("shows the complete intermediate-product and decision flow", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("全链路审计");
    expect(wrapper.text()).toContain("SceneSpec / 布局 / 相机");
    expect(wrapper.text()).toContain("spec-1");
    expect(wrapper.text()).toContain("复制 SceneSpec JSON");
    expect(wrapper.text()).toContain("白模控制图");
    expect(wrapper.text()).toContain("候选 A");
    expect(wrapper.text()).toContain("Q0–Q2");
    expect(wrapper.text()).toContain("接受主候选");
    expect(wrapper.text()).toContain("唯一 selected 已确认");
    expect(wrapper.text()).toContain("已交付小程序");
  });

  it("shows the derived structure snapshot lineage", async () => {
    clientMocks.getAdminRenderJob.mockResolvedValueOnce({
      ...succeededJob,
      structure_snapshot: {
        id: "structure-derived-1",
        floor_plan_snapshot_id: "floorplan-1",
        rooms: [],
        walls: [],
        openings: [],
        element_mesh_summary: [],
        source_structure_snapshot_id: "structure-source-1",
        edit_revision: 2,
        edit_operations: [
          { operation_id: "move-1", type: "MOVE_WALL", wall_id: "wall-1" },
        ],
      },
    });

    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("用户派生快照");
    expect(wrapper.text()).toContain("修订 2");
    expect(wrapper.text()).toContain("structure-source-1");
    expect(wrapper.text()).toContain("墙体编辑操作");
    expect(wrapper.text()).toContain("1 项");
  });

  it("keeps explicit retry for a stably failed scene", async () => {
    clientMocks.getAdminRenderJob.mockResolvedValueOnce({
      ...succeededJob,
      status: "FAILED",
      completed_scene_count: 0,
      failed_scene_count: 1,
      scenes: [
        {
          ...succeededJob.scenes?.[0],
          id: "scene-1",
          job_id: "job-1",
          room_type: "客厅",
          status: "FAILED",
          assets: [],
          failure_code: "quality_no_qualified_candidate",
          failure_origin: "system",
          failure_reason: "没有合格候选",
        },
      ],
      execution_details: [
        {
          ...succeededJob.execution_details?.[0],
          scene_id: "scene-1",
          selected_asset_id: null,
          control_maps: [],
          quality_reports: [],
          recovery_decisions: [],
        },
      ],
    });
    clientMocks.getAdminRenderJob.mockResolvedValueOnce(succeededJob);
    const wrapper = mountPage();
    await flushPromises();

    const retryButton = wrapper.findAll("button").find((button) => button.text().includes("重新生成"));
    expect(retryButton).toBeDefined();
    await retryButton?.trigger("click");
    await flushPromises();

    expect(clientMocks.retryRenderScene).toHaveBeenCalledWith("scene-1");
    expect(clientMocks.getAdminRenderJob).toHaveBeenCalledTimes(2);
  });
});
