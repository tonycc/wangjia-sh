<template>
  <el-dialog
    :model-value="modelValue"
    width="720px"
    destroy-on-close
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="dialog-header">
        <div class="dialog-title">{{ title }}</div>
        <div class="dialog-subtitle">保存模型后不会自动设为默认，可在列表页单独切换默认使用。</div>
      </div>
    </template>

    <el-form label-position="top" class="dialog-form">
      <el-form-item label="供应商预设">
        <el-radio-group v-model="presetCode" class="preset-group">
          <el-radio-button
            v-for="preset in presets"
            :key="preset.code"
            :label="preset.code"
          >
            {{ preset.name }}
          </el-radio-button>
        </el-radio-group>
      </el-form-item>

      <div class="form-grid">
        <el-form-item label="配置名称" required>
          <el-input v-model.trim="draft.name" placeholder="例如：OpenAI 主模型" />
        </el-form-item>
        <el-form-item label="协议" required>
          <el-select v-model="draft.protocol" class="protocol-select">
            <el-option label="Ali Multimodal" value="ali_multimodal" />
            <el-option label="OpenAI Images" value="openai_images" />
            <el-option label="Google Gemini" value="gemini_image" />
          </el-select>
        </el-form-item>
      </div>

      <div class="form-grid">
        <el-form-item label="请求地址模式">
          <el-segmented
            v-model="draft.endpoint_mode"
            :options="[
              { label: 'Base URL', value: 'base_url' },
              { label: 'Full URL', value: 'full_url' },
            ]"
          />
        </el-form-item>
        <el-form-item label="模型 ID" required>
          <el-input v-model.trim="draft.model_id" :placeholder="modelIdPlaceholder" />
        </el-form-item>
      </div>

      <el-form-item label="请求地址" required>
        <el-input
          v-model.trim="draft.endpoint"
          :placeholder="endpointPlaceholder"
        />
      </el-form-item>

      <div class="form-grid">
        <el-form-item :label="apiKeyLabel" :required="mode === 'create'">
          <el-input
            v-model.trim="draft.apiKeyInput"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="apiKeyPlaceholder"
          />
        </el-form-item>
      </div>

      <el-collapse>
        <el-collapse-item title="高级配置" name="advanced">
          <div class="form-grid">
            <el-form-item label="图片尺寸">
              <el-input v-model.trim="imageSize" />
            </el-form-item>
            <el-form-item label="超时秒数">
              <el-input-number v-model="timeoutSeconds" :min="1" :max="600" controls-position="right" />
            </el-form-item>
          </div>
          <el-form-item label="渲染模式">
            <el-select v-model="renderMode" class="render-mode-select">
              <el-option label="编辑模式（三图风格参考）" value="edit" />
            </el-select>
            <div class="form-tip">
              当前渲染链固定使用白模、语义图和风格参考图的编辑模式。
            </div>
          </el-form-item>
        </el-collapse-item>
      </el-collapse>
    </el-form>

    <template #footer>
      <div class="dialog-footer">
        <el-button @click="emit('update:modelValue', false)">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">
          保存模型
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ElMessage } from "element-plus";
import { computed, ref, watch } from "vue";

import type { AiModelPreset } from "../../api/client";
import type { AiModelFormState } from "./ai-model-form";
import { applyPreset, emptyAiModelForm } from "./ai-model-form";

interface Props {
  modelValue: boolean;
  form: AiModelFormState;
  mode: "create" | "edit";
  presets: AiModelPreset[];
  saving: boolean;
}

const props = defineProps<Props>();
const emit = defineEmits<{
  (event: "update:modelValue", value: boolean): void;
  (event: "save", form: AiModelFormState): void;
}>();

const draft = ref<AiModelFormState>(emptyAiModelForm());
const presetCode = ref<AiModelPreset["code"]>("custom");
const isInitializing = ref(false);

const title = computed(() => (props.mode === "create" ? "添加模型" : "编辑模型"));
const apiKeyLabel = computed(() => (props.mode === "create" ? "API Key" : "API Key 重置"));
const apiKeyPlaceholder = computed(() =>
  props.mode !== "create" ? "留空则保持不变" : "请输入 API Key",
);
const modelIdPlaceholder = computed(() => {
  if (draft.value.protocol === "openai_images") return "例如：gpt-image-1";
  if (draft.value.protocol === "gemini_image") return "例如：gemini-2.5-flash-image";
  return "例如：wan2.7-image-pro";
});
const endpointPlaceholder = computed(() => {
  if (draft.value.endpoint_mode === "full_url") {
    if (draft.value.protocol === "gemini_image") {
      return "例如：https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image:generateContent";
    }
    return "例如：https://example.com/v1/images/generations";
  }
  if (draft.value.protocol === "openai_images") return "例如：https://api.openai.com";
  if (draft.value.protocol === "gemini_image") {
    return "例如：https://generativelanguage.googleapis.com";
  }
  return "例如：https://dashscope.aliyuncs.com";
});

function cloneDraft(): AiModelFormState {
  return {
    ...draft.value,
    parameters: { ...draft.value.parameters },
  };
}

function onSave(): void {
  const payload = cloneDraft();
  if (!payload.name.trim() || !payload.endpoint.trim() || !payload.model_id.trim()) {
    ElMessage.error("请填写必填项:配置名称、请求地址、模型 ID");
    return;
  }
  if (props.mode === "create" && !payload.apiKeyInput.trim()) {
    ElMessage.error("请填写 API Key");
    return;
  }
  emit("save", payload);
}

watch(
  () => [props.form, props.modelValue] as const,
  () => {
    isInitializing.value = true;
    draft.value = {
      ...props.form,
      parameters: { ...props.form.parameters },
    };
    presetCode.value = props.form.provider_preset;
  },
  { deep: true, immediate: true },
);

watch(presetCode, (code) => {
  if (isInitializing.value) {
    isInitializing.value = false;
    return;
  }
  const preset = props.presets.find((item) => item.code === code);
  if (!preset) return;
  draft.value = applyPreset(draft.value, preset);
  if (!draft.value.name.trim()) {
    draft.value.name = preset.name;
  }
});

const imageSize = computed({
  get: () => String(draft.value.parameters.image_size ?? ""),
  set: (value: string) => {
    draft.value.parameters.image_size = value;
  },
});

const timeoutSeconds = computed({
  get: () => Number(draft.value.parameters.timeout_seconds ?? 120),
  set: (value: number) => {
    draft.value.parameters.timeout_seconds = value;
  },
});

const renderMode = computed({
  get: () => String(draft.value.parameters.render_mode ?? "edit"),
  set: (value: string) => {
    draft.value.parameters.render_mode = value;
  },
});

</script>

<style scoped>
.dialog-header {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.dialog-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.dialog-subtitle {
  font-size: 12px;
  color: var(--color-text-secondary);
}

.dialog-form {
  padding-top: 8px;
}

.preset-group {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.form-tip {
  margin-top: 6px;
  color: var(--color-text-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
