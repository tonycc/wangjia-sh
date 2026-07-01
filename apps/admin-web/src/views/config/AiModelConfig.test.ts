import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const clientMocks = vi.hoisted(() => ({
  createAdminAiModel: vi.fn(),
  deleteAdminAiModel: vi.fn(),
  listAdminAiModelPresets: vi.fn(),
  listAdminAiModels: vi.fn(),
  setAdminAiModelDefault: vi.fn(),
  testAdminAiModelConnection: vi.fn(),
  testAdminAiModelGeneration: vi.fn(),
  updateAdminAiModel: vi.fn(),
}));

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    createAdminAiModel: clientMocks.createAdminAiModel,
    deleteAdminAiModel: clientMocks.deleteAdminAiModel,
    getErrorMessage: (error: unknown) => (error instanceof Error ? error.message : "error"),
    listAdminAiModelPresets: clientMocks.listAdminAiModelPresets,
    listAdminAiModels: clientMocks.listAdminAiModels,
    setAdminAiModelDefault: clientMocks.setAdminAiModelDefault,
    testAdminAiModelConnection: clientMocks.testAdminAiModelConnection,
    testAdminAiModelGeneration: clientMocks.testAdminAiModelGeneration,
    updateAdminAiModel: clientMocks.updateAdminAiModel,
  };
});

import AiModelConfig from "./AiModelConfig.vue";

const dialogStub = defineComponent({
  name: "AiModelDialog",
  props: {
    form: { type: Object, required: true },
    modelValue: { type: Boolean, required: true },
    presets: { type: Array, required: true },
    saving: { type: Boolean, required: true },
  },
  template: `<div class="dialog-stub" :data-open="String(modelValue)"></div>`,
});

const presets = [
  {
    code: "openai",
    name: "OpenAI",
    protocol: "openai_images",
    endpoint: "https://api.openai.com/v1",
    endpoint_mode: "base_url",
    default_model_id: "gpt-image-2",
    parameters: {},
  },
  {
    code: "bailian_token_plan",
    name: "百炼 Token Plan",
    protocol: "ali_multimodal",
    endpoint: null,
    endpoint_mode: "base_url",
    default_model_id: "qwen-image-2.0-pro",
    parameters: {},
  },
];

function mountPage() {
  return mount(AiModelConfig, {
    global: {
      plugins: [ElementPlus],
      stubs: {
        AiModelDialog: dialogStub,
      },
    },
  });
}

describe("AiModelConfig", () => {
  beforeEach(() => {
    clientMocks.listAdminAiModelPresets.mockResolvedValue(presets);
    clientMocks.listAdminAiModels.mockResolvedValue([
      {
        id: "m-default",
        name: "Default Model",
        provider_preset: "openai",
        protocol: "openai_images",
        endpoint_mode: "base_url",
        endpoint: "https://api.openai.com/v1",
        model_id: "gpt-image-2",
        parameters: {},
        api_key_configured: true,
        api_key_masked: "****1234",
        is_default: true,
        verification_status: "passed",
        last_tested_at: "2026-07-01T00:00:00Z",
        last_test_message: "ok",
      },
      {
        id: "m-unverified",
        name: "Draft Model",
        provider_preset: "bailian_token_plan",
        protocol: "ali_multimodal",
        endpoint_mode: "base_url",
        endpoint: "",
        model_id: "qwen-image-2.0-pro",
        parameters: {},
        api_key_configured: true,
        api_key_masked: "****5678",
        is_default: false,
        verification_status: "unverified",
        last_tested_at: null,
        last_test_message: null,
      },
    ]);
    clientMocks.createAdminAiModel.mockResolvedValue(undefined);
    clientMocks.updateAdminAiModel.mockResolvedValue(undefined);
    clientMocks.deleteAdminAiModel.mockResolvedValue(undefined);
    clientMocks.testAdminAiModelConnection.mockResolvedValue(undefined);
    clientMocks.testAdminAiModelGeneration.mockResolvedValue({
      success: true,
      message: "实际生成成功",
      tested_at: "2026-07-01T00:00:00Z",
    });
    clientMocks.setAdminAiModelDefault.mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows warning when there is no default model", async () => {
    clientMocks.listAdminAiModels.mockResolvedValueOnce([
      {
        id: "m-only",
        name: "Only Model",
        provider_preset: "openai",
        protocol: "openai_images",
        endpoint_mode: "base_url",
        endpoint: "https://api.openai.com/v1",
        model_id: "gpt-image-2",
        parameters: {},
        api_key_configured: true,
        api_key_masked: "****1234",
        is_default: false,
        verification_status: "failed",
        last_tested_at: null,
        last_test_message: "failed",
      },
    ]);

    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("尚未配置默认 AI 模型");
  });

  it("opens dialog after clicking 添加模型", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="add-model"]').trigger("click");

    expect(wrapper.get(".dialog-stub").attributes("data-open")).toBe("true");
  });

  it("confirms before calling 实际生成测试", async () => {
    const confirmSpy = vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="test-generation-m-default"]').trigger("click");
    await flushPromises();

    expect(confirmSpy).toHaveBeenCalledOnce();
    expect(clientMocks.testAdminAiModelGeneration).toHaveBeenCalledWith("m-default");
  });

  it("disables 设置默认 for unverified models", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.get('[data-action="set-default-m-unverified"]').attributes("disabled")).toBeDefined();
  });

  it("does not render delete action for the default model", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.find('[data-action="delete-m-default"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="delete-m-unverified"]').exists()).toBe(true);
  });
});
