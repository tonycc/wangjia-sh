import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AdminRenderJobDetail } from "../../api/client";

const clientMocks = vi.hoisted(() => ({
  getAdminRenderJob: vi.fn(),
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
  };
});

import RenderJobDetail from "./detail.vue";

const succeededJob: AdminRenderJobDetail = {
  id: "job-1",
  user_id: "user-1",
  status: "SUCCEEDED",
  version: 2,
  parent_job_id: "job-0",
  room_label: "客厅",
  user_prompt: "灯光更暖一点",
  clay_categories: ["沙发", "茶几"],
  base_image_url: "https://storage.test/base.jpg",
  style_reference_image_url: "https://storage.test/style.jpg",
  result_image_url: "https://storage.test/result.jpg",
  completed_scene_count: 1,
  failed_scene_count: 0,
  created_at: "2026-12-27T02:00:00Z",
  updated_at: "2026-12-27T02:01:00Z",
  style_template: {
    id: "style-1",
    code: "modern_wood",
    name: "现代原木",
    description: "现代原木",
    enabled: true,
    prompt_config: {},
  },
  input_profile: {
    model_protocol: "ali_multimodal",
    model_name: "wan2.7-image",
    input_recipe: "direct_4x3_v1",
  },
  scenes: [
    {
      id: "scene-1",
      job_id: "job-1",
      room_type: "living_room",
      result_state: "ai_result",
      status: "SUCCEEDED",
      assets: [
        {
          id: "asset-1",
          scene_id: "scene-1",
          image_url: "https://storage.test/result.jpg",
          width: 1536,
          height: 1152,
          status: "selected",
          variant: "ai_primary",
        },
      ],
    },
  ],
  execution_details: [
    {
      scene_id: "scene-1",
      selected_asset_id: "asset-1",
      attempts: [
        {
          id: "att-1",
          attempt_type: "generation",
          attempt_no: 1,
          status: "SUCCEEDED",
          model_name: "wan2.7-image",
          prompt: "输入图1是目标客厅的三维空间透视底图。",
          provider_request_id: "req-123",
          duration_ms: 8200,
        },
      ],
    },
  ],
};

describe("RenderJobDetail", () => {
  beforeEach(() => {
    clientMocks.getAdminRenderJob.mockReset();
    clientMocks.getAdminRenderJob.mockResolvedValue(succeededJob);
  });

  it("renders direct 4:3 base/style/result images, clay categories, and billing attempts", async () => {
    const wrapper = mount(RenderJobDetail, {
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("现代原木");
    expect(wrapper.text()).toContain("沙发、茶几");
    expect(wrapper.text()).toContain("灯光更暖一点");
    expect(wrapper.text()).toContain("wan2.7-image");
    expect(wrapper.text()).toContain("req-123");
    expect(wrapper.text()).toContain("输入图1是目标客厅的三维空间透视底图。");
  });
});
