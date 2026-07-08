import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { AiModelPreset } from "../../api/client";
import AiModelDialog from "./AiModelDialog.vue";
import { emptyAiModelForm, type AiModelFormState } from "./ai-model-form";

const presets: AiModelPreset[] = [
  {
    code: "openai",
    name: "OpenAI",
    protocol: "openai_images",
    endpoint_mode: "base_url",
    endpoint: "https://api.openai.com/v1",
    default_model_id: "gpt-image-2",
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
    expect(values["例如：gpt-image-2"]).toBe("custom-model-v2");
    expect(values["例如：https://example.com/v1/images/generations"]).toBe("https://my-api.example.com/v1/images");
  });

  it("offers liblib_ultra as a selectable protocol (L4 硬约束)", async () => {
    const wrapper = mount(AiModelDialog, {
      props: {
        modelValue: true, form: emptyAiModelForm(), mode: "create", presets, saving: false,
      },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    // 协议下拉硬编码选项须含 liblib_ultra(OPT4-3 T6 补齐,否则 UI 选不到);
    // el-option 懒渲染进 teleport,用组件实例查 value 而非 html 文本
    const optionValues = wrapper
      .findAllComponents({ name: "ElOption" })
      .map((option) => option.props("value"));
    expect(optionValues).toContain("liblib_ultra");
  });

  it("combines AccessKey and SecretKey into api_key for liblib on save", async () => {
    const liblibForm: AiModelFormState = {
      ...emptyAiModelForm(),
      name: "星流", protocol: "liblib_ultra", provider_preset: "liblib",
      endpoint: "https://openapi.liblibai.cloud", model_id: "star-3-ultra",
    };
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: liblibForm, mode: "create", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();

    const passwords = wrapper.findAll('input[type="password"]');
    await passwords[0]!.setValue("AK-abc"); // AccessKey
    await passwords[1]!.setValue("SK-xyz"); // SecretKey
    await wrapper.find("button.el-button--primary").trigger("click");
    await flushPromises();

    const saved = wrapper.emitted("save")?.[0]?.[0] as AiModelFormState;
    expect(saved.apiKeyInput).toBe("AK-abc:SK-xyz"); // 拼成后端认的 AK:SK
  });

  it("blocks save when liblib SecretKey is missing", async () => {
    const liblibForm: AiModelFormState = {
      ...emptyAiModelForm(),
      name: "星流", protocol: "liblib_ultra",
      endpoint: "https://openapi.liblibai.cloud", model_id: "star-3-ultra",
    };
    const wrapper = mount(AiModelDialog, {
      props: { modelValue: true, form: liblibForm, mode: "create", presets, saving: false },
      global: { plugins: [ElementPlus] },
    });
    await flushPromises();
    await wrapper.findAll('input[type="password"]')[0]!.setValue("AK-only");
    await wrapper.find("button.el-button--primary").trigger("click");
    await flushPromises();

    expect(wrapper.emitted("save")).toBeUndefined(); // 缺 SecretKey → 不发请求
  });
});
