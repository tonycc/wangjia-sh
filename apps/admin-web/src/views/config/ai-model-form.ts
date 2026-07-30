import type {
  AiModelCreate,
  AiModelPreset,
  AiModelResponse,
  AiModelUpdate,
} from "../../api/client";

export interface AiModelFormState {
  id: string | null;
  name: string;
  provider_preset: AiModelCreate["provider_preset"];
  protocol: AiModelCreate["protocol"];
  endpoint_mode: AiModelCreate["endpoint_mode"];
  endpoint: string;
  model_id: string;
  apiKeyInput: string;
  parameters: Record<string, string | number>;
}

type FormParameterValue = string | number;

function normalizeParameters(
  parameters: Record<string, unknown> | undefined,
): Record<string, FormParameterValue> {
  const normalized: Record<string, FormParameterValue> = {};
  for (const [key, value] of Object.entries(parameters ?? {})) {
    if (typeof value === "string" || typeof value === "number") {
      normalized[key] = value;
    }
  }
  return normalized;
}

function compactParameters(
  parameters: Record<string, FormParameterValue>,
): Record<string, FormParameterValue> {
  const compacted: Record<string, FormParameterValue> = {};
  for (const [key, value] of Object.entries(parameters)) {
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (trimmed) compacted[key] = trimmed;
      continue;
    }
    compacted[key] = value;
  }
  return compacted;
}

export function emptyAiModelForm(): AiModelFormState {
  return {
    id: null,
    name: "",
    provider_preset: "custom",
    protocol: "ali_multimodal",
    endpoint_mode: "base_url",
    endpoint: "",
    model_id: "",
    apiKeyInput: "",
    parameters: { render_mode: "edit" },
  };
}

export function applyPreset(
  form: AiModelFormState,
  preset: AiModelPreset,
): AiModelFormState {
  const base = { ...form };
  return {
    ...base,
    provider_preset: preset.code as AiModelCreate["provider_preset"],
    protocol: preset.protocol ?? base.protocol,
    endpoint_mode: preset.endpoint_mode,
    endpoint: preset.endpoint ?? "",
    model_id: preset.default_model_id ?? "",
    parameters: normalizeParameters(preset.parameters),
  };
}

export function toCreatePayload(form: AiModelFormState): AiModelCreate {
  return {
    name: form.name.trim(),
    provider_preset: form.provider_preset,
    protocol: form.protocol,
    endpoint_mode: form.endpoint_mode,
    endpoint: form.endpoint.trim(),
    model_id: form.model_id.trim(),
    api_key: form.apiKeyInput.trim(),
    parameters: compactParameters(form.parameters),
  };
}

export function toUpdatePayload(form: AiModelFormState): AiModelUpdate {
  const payload: AiModelUpdate = {
    name: form.name.trim(),
    provider_preset: form.provider_preset,
    protocol: form.protocol,
    endpoint_mode: form.endpoint_mode,
    endpoint: form.endpoint.trim(),
    model_id: form.model_id.trim(),
    clear_api_key: false,
    parameters: compactParameters(form.parameters),
  };
  const apiKey = form.apiKeyInput.trim();
  if (apiKey) {
    payload.api_key = apiKey;
  }
  return payload;
}

export function formFromAiModel(model: AiModelResponse): AiModelFormState {
  const parameters = normalizeParameters(model.parameters);
  if (parameters.render_mode === undefined) {
    parameters.render_mode = "edit";
  }
  return {
    id: model.id,
    name: model.name,
    provider_preset: model.provider_preset as AiModelCreate["provider_preset"],
    protocol: model.protocol,
    endpoint_mode: model.endpoint_mode,
    endpoint: model.endpoint,
    model_id: model.model_id,
    apiKeyInput: "",
    parameters,
  };
}
