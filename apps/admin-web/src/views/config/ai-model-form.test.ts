import { describe, expect, it } from "vitest";
import {
  applyPreset,
  emptyAiModelForm,
  formFromAiModel,
  toCreatePayload,
  toUpdatePayload,
} from "./ai-model-form";
import type { AiModelPreset } from "../../api/client";

const bailianPreset: AiModelPreset = {
  code: "bailian_token_plan",
  name: "百炼 Token Plan",
  protocol: "ali_multimodal",
  endpoint: null,
  endpoint_mode: "base_url",
  default_model_id: "qwen-image-2.0-pro",
  parameters: {
    image_size: "1024*1024",
    timeout_seconds: 300,
    render_mode: "edit",
  },
};

describe("ai-model-form", () => {
  it("applies 百炼 Token Plan preset without classifying it as OpenAI", () => {
    const form = applyPreset(emptyAiModelForm(), bailianPreset);

    expect(form.provider_preset).toBe("bailian_token_plan");
    expect(form.protocol).toBe("ali_multimodal");
    expect(form.endpoint).toBe("");
    expect(form.parameters.render_mode).toBe("edit");
  });

  it("adds edit mode when loading a legacy model without render_mode", () => {
    const form = formFromAiModel({
      id: "model-1",
      name: "Legacy Model",
      provider_preset: "wanxiang",
      protocol: "ali_multimodal",
      endpoint_mode: "base_url",
      endpoint: "https://dashscope.aliyuncs.com",
      model_id: "wan2.7-image-pro",
      parameters: { image_size: "2K" },
      api_key_configured: true,
      api_key_masked: "****",
      is_default: true,
      verification_status: "passed",
      last_tested_at: null,
      last_test_message: null,
    });

    expect(form.parameters.render_mode).toBe("edit");
  });

  it("does not send an empty API key when editing", () => {
    const payload = toUpdatePayload({
      ...emptyAiModelForm(),
      id: "model-1",
      name: "Edited Model",
      apiKeyInput: "",
    });

    expect(payload).not.toHaveProperty("api_key");
  });

  it("preserves advanced parameters when creating payloads", () => {
    const payload = toCreatePayload({
      ...emptyAiModelForm(),
      name: "OpenAI Main",
      provider_preset: "wanxiang",
      protocol: "ali_multimodal",
      endpoint_mode: "base_url",
      endpoint: "https://dashscope.aliyuncs.com",
      model_id: "gpt-image-2",
      apiKeyInput: "secret-key",
      parameters: {
        image_size: "1024x1024",
        quality: "high",
        output_format: "png",
        timeout_seconds: 180,
      },
    });

    expect(payload.parameters).toEqual({
      image_size: "1024x1024",
      quality: "high",
      output_format: "png",
      timeout_seconds: 180,
    });
  });
});
