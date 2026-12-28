import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AiModelPreset } from "../../api/client";
import AiModelDialog from "./AiModelDialog.vue";
import { emptyAiModelForm, type AiModelFormState } from "./ai-model-form";

const discoverAdminAiModelsMock = vi.fn();

vi.mock("../../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/client")>();
  return {
    ...actual,
    discoverAdminAiModels: (...args: unknown[]) => discoverAdminAiModelsMock(...args),
  };
});

const presets: AiModelPreset[] = [
  {
    code: "wanxiang",
    name: "通义万相",
    protocol: "ali_multimodal",
    endpoint_mode: "base_url",
    endpoint: "https://dashscope.aliyuncs.com",
    default_model_id: "wan2.7-image-pro",
    parameters: {},
  },
  {
    code: "bailian_token_plan",
    name: "百炼 Token Plan",
    protocol: "ali_multimodal",
    endpoint_mode: "base_url",
    endpoint: null,
    default_model_id: "qwen-image-2.0-pro",
    parameters: {},
  },
];

const savedModel: AiModelFormState = {
  id: "m-1",
  name: "我的自定义模型",
  provider_preset: "bailian_token_plan",
  protocol: "ali_multimodal",
  endpoint_mode: "full_url",
  endpoint: "https://my-api.example.com/v1/images",
  model_id: "custom-model-v2",
  apiKeyInput: "",
  parameters: { image_size: "1024x1024", timeout_seconds: 180 },
};

function inputs(wrapper: ReturnType<typeof mount>) {
  const allInputs = wrapper.findAll("input");
  const result: Record<string, string> = {};
  for (let i = 0; i < allInputs.length; i++) {
    const el = allInputs[i]!.element as HTMLInputElement;
    if (el.type === "radio") continue;
    result[el.placeholder || `input-${i}`] = el.value;
  }
  return result;
}

describe("AiModelDialog", () => {
  beforeEach(() => {
    discoverAdminAiModelsMock.mockReset();
    discoverAdminAiModelsMock.mockResolvedValue({ models: [] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("pre-populates name, model_id, and endpoint from saved model in edit mode", async () => {
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: savedModel, mode: "edit", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    const values = inputs(wrapper);

    expect(values["例如：OpenAI 主模型"]).toBe("我的自定义模型");
    expect(values["例如：https://example.com/v1/images/generations"]).toBe(
      "https://my-api.example.com/v1/images",
    );
    const modelSelect = wrapper
      .findAllComponents({ name: "ElSelect" })
      .find((select) => select.classes().includes("model-id-select"));
    expect(modelSelect?.props("modelValue")).toBe("custom-model-v2");
  });

  it("auto-discovers remote models when endpoint and api key are filled", async () => {
    vi.useFakeTimers();
    discoverAdminAiModelsMock.mockResolvedValue({
      models: ["gpt-image-1", "gpt-image-1-mini"],
    });
    const form: AiModelFormState = {
      ...emptyAiModelForm(),
      name: "OpenAI",
      provider_preset: "openai",
      protocol: "openai_images",
      endpoint: "https://api.openai.com",
    };
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form, mode: "create", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    await wrapper.find('input[type="password"]').setValue("sk-test-key");
    vi.advanceTimersByTime(450);
    await flushPromises();

    expect(discoverAdminAiModelsMock).toHaveBeenCalledWith({
      protocol: "openai_images",
      endpoint_mode: "base_url",
      endpoint: "https://api.openai.com",
      api_key: "sk-test-key",
      saved_model_id: undefined,
    });
    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("gpt-image-1");
    expect(optionValues).toContain("gpt-image-1-mini");
  });

  it("auto-discovers remote models in edit mode using saved_model_id", async () => {
    vi.useFakeTimers();
    discoverAdminAiModelsMock.mockResolvedValue({
      models: ["wan2.7-image-pro", "qwen-image-2.0-pro"],
    });
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: savedModel, mode: "edit", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    vi.advanceTimersByTime(450);
    await flushPromises();

    expect(discoverAdminAiModelsMock).toHaveBeenCalledWith({
      protocol: "ali_multimodal",
      endpoint_mode: "full_url",
      endpoint: "https://my-api.example.com/v1/images",
      api_key: undefined,
      saved_model_id: "m-1",
    });
    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("custom-model-v2");
    expect(optionValues).toContain("wan2.7-image-pro");
  });

  it("offers ali_multimodal, openai_images, and gemini_image as selectable protocols", async () => {
    const wrapper = mount(AiModelDialog, {
      props: {
        modelValue: true, form: emptyAiModelForm(), mode: "create", presets, saving: false,
      },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("ali_multimodal");
    expect(optionValues).toContain("openai_images");
    expect(optionValues).toContain("gemini_image");
    expect(optionValues).not.toContain("liblib_ultra");
  });

  it("only offers the current edit mode", async () => {
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: savedModel, mode: "edit", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("edit");
    expect(optionValues).not.toContain("reference");
  });

  it("saves plain API key for ali_multimodal on create", async () => {
    const form: AiModelFormState = {
      ...emptyAiModelForm(),
      name: "万相", protocol: "ali_multimodal", provider_preset: "wanxiang",
      endpoint: "https://dashscope.aliyuncs.com", model_id: "wan2.7-image-pro",
    };
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form, mode: "create", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    await wrapper.find('input[type="password"]').setValue("plain-api-key");
    await wrapper.find("button.el-button--primary").trigger("click");
    await flushPromises();

    const saved = wrapper.emitted("save")?.[0]?.[0] as AiModelFormState;
    expect(saved.apiKeyInput).toBe("plain-api-key");
  });

  it("blocks save when API key is missing on create", async () => {
    const form: AiModelFormState = {
      ...emptyAiModelForm(),
      name: "万相", protocol: "ali_multimodal",
      endpoint: "https://dashscope.aliyuncs.com", model_id: "wan2.7-image-pro",
    };
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form, mode: "create", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    await wrapper.find("button.el-button--primary").trigger("click");
    await flushPromises();

    expect(wrapper.emitted("save")).toBeUndefined();
  });
});
