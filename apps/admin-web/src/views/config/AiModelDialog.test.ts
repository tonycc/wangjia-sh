import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { AiModelPreset } from "../../api/client";
import AiModelDialog from "./AiModelDialog.vue";
import { emptyAiModelForm, type AiModelFormState } from "./ai-model-form";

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
  it("pre-populates name, model_id, and endpoint from saved model in edit mode", async () => {
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: savedModel, mode: "edit", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    const values = inputs(wrapper);

    expect(values["例如：OpenAI 主模型"]).toBe("我的自定义模型");
    expect(values["例如：wan2.7-image-pro"]).toBe("custom-model-v2");
    expect(values["例如：https://example.com/v1/images/generations"]).toBe("https://my-api.example.com/v1/images");
  });

  it("offers only ali_multimodal as the selectable protocol (stage D)", async () => {
    const wrapper = mount(AiModelDialog, {
      props: {
        modelValue: true, form: emptyAiModelForm(), mode: "create", presets, saving: false,
      },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    // 阶段 D 起只保留 ali_multimodal;已删除协议(openai_images/liblib_ultra)不可选
    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("ali_multimodal");
    expect(optionValues).not.toContain("openai_images");
    expect(optionValues).not.toContain("liblib_ultra");
  });

  it("offers edit mode for style reference input", async () => {
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: savedModel, mode: "edit", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("edit");
    expect(optionValues).toContain("reference");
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
