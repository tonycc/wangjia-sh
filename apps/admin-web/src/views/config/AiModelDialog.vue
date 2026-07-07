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
        <el-form-item label="配置名称">
          <el-input v-model.trim="draft.name" placeholder="例如：OpenAI 主模型" />
        </el-form-item>
        <el-form-item label="协议">
          <el-select v-model="draft.protocol">
            <el-option label="Ali Multimodal" value="ali_multimodal" />
            <el-option label="OpenAI Images" value="openai_images" />
            <el-option label="LiblibAI 星流 (L4 硬约束)" value="liblib_ultra" />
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
        <el-form-item label="模型 ID">
          <el-input v-model.trim="draft.model_id" placeholder="例如：gpt-image-2" />
        </el-form-item>
      </div>

      <el-form-item label="请求地址">
        <el-input
          v-model.trim="draft.endpoint"
          :placeholder="draft.endpoint_mode === 'base_url' ? '例如：https://api.openai.com/v1' : '例如：https://example.com/v1/images/generations'"
        />
      </el-form-item>

      <el-form-item :label="mode === 'create' ? 'API Key' : 'API Key 重置'">
        <el-input
          v-model.trim="draft.apiKeyInput"
          type="password"
          show-password
          autocomplete="new-password"
          :placeholder="mode === 'create' ? '请输入 API Key' : '留空则保持不变'"
        />
      </el-form-item>

      <el-collapse>
        <el-collapse-item title="高级配置" name="advanced">
          <div class="form-grid">
            <el-form-item label="图片尺寸">
              <el-input v-model.trim="imageSize" />
            </el-form-item>
            <el-form-item label="超时秒数">
              <el-input-number v-model="timeoutSeconds" :min="1" :max="600" controls-position="right" />
            </el-form-item>
            <el-form-item v-if="draft.protocol === 'openai_images'" label="质量">
              <el-select v-model="quality">
                <el-option label="low" value="low" />
                <el-option label="medium" value="medium" />
                <el-option label="high" value="high" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="draft.protocol === 'openai_images'" label="输出格式">
              <el-select v-model="outputFormat">
                <el-option label="jpeg" value="jpeg" />
                <el-option label="png" value="png" />
                <el-option label="webp" value="webp" />
              </el-select>
            </el-form-item>
            <el-form-item v-if="draft.protocol === 'liblib_ultra'" label="控制类型">
              <el-select v-model="controlType">
                <el-option label="线稿 (line)" value="line" />
                <el-option label="深度 (depth)" value="depth" />
                <el-option label="姿态 (pose)" value="pose" />
              </el-select>
            </el-form-item>
          </div>
        </el-collapse-item>
      </el-collapse>
    </el-form>

    <template #footer>
      <div class="dialog-footer">
        <el-button @click="emit('update:modelValue', false)">取消</el-button>
        <el-button type="primary" :loading="saving" @click="emit('save', cloneDraft())">
          保存模型
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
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

function cloneDraft(): AiModelFormState {
  return {
    ...draft.value,
    parameters: { ...draft.value.parameters },
  };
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

const quality = computed({
  get: () => String(draft.value.parameters.quality ?? "low"),
  set: (value: string) => {
    draft.value.parameters.quality = value;
  },
});

const outputFormat = computed({
  get: () => String(draft.value.parameters.output_format ?? "jpeg"),
  set: (value: string) => {
    draft.value.parameters.output_format = value;
  },
});

// liblib_ultra 控制类型(controlType=line/depth/pose);其余参数(ultra_template 等)
// 经 preset 透传保留,不在此暴露
const controlType = computed({
  get: () => String(draft.value.parameters.control_type ?? "line"),
  set: (value: string) => {
    draft.value.parameters.control_type = value;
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
