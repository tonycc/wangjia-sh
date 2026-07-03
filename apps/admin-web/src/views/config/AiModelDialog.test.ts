import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { AiModelPreset } from "../../api/client";
import AiModelDialog from "./AiModelDialog.vue";
import type { AiModelFormState } from "./ai-model-form";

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
});
