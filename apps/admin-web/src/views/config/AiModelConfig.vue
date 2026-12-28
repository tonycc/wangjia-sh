<template>
  <div v-loading="loading" class="ai-model-panel content-panel config-panel">
    <div class="panel-heading ai-model-heading">
      <div>
        <div class="panel-title">AI 模型</div>
        <div class="status-note">
          默认使用的模型会进入渲染主链路。支持 Ali Multimodal（含百炼 Token Plan）、OpenAI Images 与 Google Gemini 协议，提供基础连接测试和实际生成测试。
        </div>
      </div>
      <el-button type="primary" data-action="add-model" @click="openCreateDialog">
        添加模型
      </el-button>
    </div>

    <el-alert
      v-if="!hasDefaultModel"
      title="尚未配置默认 AI 模型"
      type="warning"
      show-icon
      :closable="false"
      class="default-warning"
    />

    <div class="model-list">
      <el-empty v-if="!models.length && !loading" description="暂无 AI 模型，请先添加模型。" />

      <article
        v-for="model in models"
        :key="model.id"
        class="model-card"
        :class="{ 'model-card--default': model.is_default }"
      >
        <div class="model-card__main">
          <div class="model-card__header">
            <div>
              <div class="model-card__name">{{ model.name }}</div>
              <div class="model-card__meta">
                <span>{{ presetName(model.provider_preset) }}</span>
                <span>{{ protocolLabel(model.protocol) }}</span>
                <span>{{ model.model_id }}</span>
              </div>
            </div>
            <div class="model-card__tags">
              <el-tag v-if="model.is_default" type="success" effect="dark">默认使用</el-tag>
              <el-tag :type="statusTagType(model.verification_status)" effect="plain">
                {{ statusLabel(model.verification_status) }}
              </el-tag>
            </div>
          </div>

          <div class="model-card__details">
            <div class="detail-item">
              <span class="detail-label">请求地址</span>
              <span class="detail-value">{{ model.endpoint || "未预设" }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">地址模式</span>
              <span class="detail-value">{{ model.endpoint_mode }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-label">密钥状态</span>
              <span class="detail-value">
                {{ model.api_key_configured ? `已配置 ${model.api_key_masked}` : "未配置" }}
              </span>
            </div>
          </div>

          <el-alert
            v-if="model.last_test_message"
            :title="model.last_test_message"
            :type="model.verification_status === 'passed' ? 'success' : 'warning'"
            :closable="false"
            show-icon
            class="model-card__alert"
          />
        </div>

        <div class="model-card__actions">
          <el-button plain @click="openEditDialog(model)">编辑</el-button>
          <el-button
            plain
            :loading="testingConnectionId === model.id"
            @click="runConnectionTest(model.id)"
          >
            基础连接测试
          </el-button>
          <el-button
            type="warning"
            plain
            :data-action="`test-generation-${model.id}`"
            :loading="testingGenerationId === model.id"
            @click="runGenerationTest(model.id)"
          >
            实际生成测试
          </el-button>
          <el-button
            type="success"
            plain
            :data-action="`set-default-${model.id}`"
            :disabled="model.verification_status !== 'passed' || model.is_default"
            :loading="settingDefaultId === model.id"
            @click="runSetDefault(model)"
          >
            设为默认
          </el-button>
          <el-button
            v-if="!model.is_default"
            type="danger"
            plain
            :data-action="`delete-${model.id}`"
            :loading="deletingId === model.id"
            @click="runDelete(model)"
          >
            删除
          </el-button>
        </div>
      </article>
    </div>

    <AiModelDialog
      v-model="dialogVisible"
      :form="dialogForm"
      :mode="dialogMode"
      :presets="presets"
      :saving="saving"
      @save="saveModel"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";

import {
  createAdminAiModel,
  deleteAdminAiModel,
  getErrorMessage,
  listAdminAiModelPresets,
  listAdminAiModels,
  setAdminAiModelDefault,
  testAdminAiModelConnection,
  testAdminAiModelGeneration,
  updateAdminAiModel,
  type AiModelPreset,
  type AiModelResponse,
} from "../../api/client";
import AiModelDialog from "./AiModelDialog.vue";
import {
  emptyAiModelForm,
  formFromAiModel,
  toCreatePayload,
  toUpdatePayload,
  type AiModelFormState,
} from "./ai-model-form";

const loading = ref(false);
const saving = ref(false);
const presets = ref<AiModelPreset[]>([]);
const models = ref<AiModelResponse[]>([]);
const dialogVisible = ref(false);
const dialogMode = ref<"create" | "edit">("create");
const dialogForm = ref<AiModelFormState>(emptyAiModelForm());
const testingConnectionId = ref<string | null>(null);
const testingGenerationId = ref<string | null>(null);
const settingDefaultId = ref<string | null>(null);
const deletingId = ref<string | null>(null);

const presetNameMap = computed(() => {
  return new Map(presets.value.map((preset) => [preset.code, preset.name]));
});

const hasDefaultModel = computed(() => models.value.some((item) => item.is_default));

function protocolLabel(protocol: AiModelResponse["protocol"]): string {
  if (protocol === "ali_multimodal") return "Ali Multimodal";
  if (protocol === "openai_images") return "OpenAI Images";
  if (protocol === "gemini_image") return "Google Gemini";
  return protocol;
}

function statusLabel(status: AiModelResponse["verification_status"]): string {
  if (status === "passed") return "已验证";
  if (status === "failed") return "验证失败";
  return "未验证";
}

function statusTagType(status: AiModelResponse["verification_status"]): "success" | "warning" | "info" {
  if (status === "passed") return "success";
  if (status === "failed") return "warning";
  return "info";
}

function presetName(code: string): string {
  return presetNameMap.value.get(code) ?? code;
}

async function loadData(): Promise<void> {
  loading.value = true;
  try {
    const [presetList, modelList] = await Promise.all([
      listAdminAiModelPresets(),
      listAdminAiModels(),
    ]);
    presets.value = presetList;
    models.value = modelList;
  } catch (error) {
    ElMessage.error(getErrorMessage(error));
  } finally {
    loading.value = false;
  }
}

function openCreateDialog(): void {
  dialogMode.value = "create";
  dialogForm.value = emptyAiModelForm();
  dialogVisible.value = true;
}

function openEditDialog(model: AiModelResponse): void {
  dialogMode.value = "edit";
  dialogForm.value = formFromAiModel(model);
  dialogVisible.value = true;
}

async function saveModel(form: AiModelFormState): Promise<void> {
  saving.value = true;
  try {
    if (dialogMode.value === "create") {
      await createAdminAiModel(toCreatePayload(form));
      ElMessage.success("模型已创建");
    } else if (form.id) {
      await updateAdminAiModel(form.id, toUpdatePayload(form));
      ElMessage.success("模型已更新");
    }
    dialogVisible.value = false;
    await loadData();
  } catch (error) {
    ElMessage.error(getErrorMessage(error));
  } finally {
    saving.value = false;
  }
}

async function runConnectionTest(id: string): Promise<void> {
  testingConnectionId.value = id;
  try {
    const result = await testAdminAiModelConnection(id);
    ElMessage[result.success ? "success" : "warning"](result.message);
    await loadData();
  } catch (error) {
    ElMessage.error(getErrorMessage(error));
  } finally {
    testingConnectionId.value = null;
  }
}

async function runGenerationTest(id: string): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "实际生成测试会调用一次真实图片生成，成功时可能产生费用。确定继续吗？",
      "确认实际生成测试",
      {
        confirmButtonText: "确认测试",
        cancelButtonText: "取消",
        type: "warning",
      },
    );
  } catch {
    return;
  }
  testingGenerationId.value = id;
  try {
    const result = await testAdminAiModelGeneration(id);
    ElMessage[result.success ? "success" : "warning"](result.message);
    await loadData();
  } catch (error) {
    ElMessage.error(getErrorMessage(error));
  } finally {
    testingGenerationId.value = null;
  }
}

async function runSetDefault(model: AiModelResponse): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `将 ${model.name} 设为默认使用后，后续渲染会切换到该模型。确定继续吗？`,
      "确认默认模型",
      {
        confirmButtonText: "设为默认",
        cancelButtonText: "取消",
        type: "warning",
      },
    );
  } catch {
    return;
  }
  settingDefaultId.value = model.id;
  try {
    await setAdminAiModelDefault(model.id);
    ElMessage.success("默认模型已更新");
    await loadData();
  } catch (error) {
    ElMessage.error(getErrorMessage(error));
  } finally {
    settingDefaultId.value = null;
  }
}

async function runDelete(model: AiModelResponse): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除模型 ${model.name} 后无法恢复。确定继续吗？`,
      "确认删除模型",
      {
        confirmButtonText: "确认删除",
        cancelButtonText: "取消",
        type: "warning",
      },
    );
  } catch {
    return;
  }
  deletingId.value = model.id;
  try {
    await deleteAdminAiModel(model.id);
    ElMessage.success("模型已删除");
    await loadData();
  } catch (error) {
    ElMessage.error(getErrorMessage(error));
  } finally {
    deletingId.value = null;
  }
}

onMounted(() => {
  void loadData();
});
</script>

<style scoped>
.ai-model-panel {
  max-width: 980px;
}

.ai-model-heading {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}

.default-warning {
  margin-bottom: 18px;
}

.model-list {
  display: grid;
  gap: 16px;
}

.model-card {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 18px;
  padding: 20px;
  border-radius: 18px;
  border: 1px solid rgba(21, 88, 194, 0.12);
  background:
    radial-gradient(circle at top right, rgba(80, 150, 255, 0.12), transparent 34%),
    linear-gradient(135deg, rgba(255, 255, 255, 0.98), rgba(245, 248, 255, 0.96));
  box-shadow: 0 18px 45px rgba(32, 62, 120, 0.08);
}

.model-card--default {
  border-color: rgba(48, 153, 117, 0.28);
  background:
    radial-gradient(circle at top right, rgba(68, 202, 154, 0.16), transparent 36%),
    linear-gradient(135deg, rgba(255, 255, 255, 0.98), rgba(242, 251, 247, 0.98));
}

.model-card__main {
  min-width: 0;
}

.model-card__header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.model-card__name {
  font-size: 18px;
  font-weight: 600;
  color: var(--color-text-primary);
}

.model-card__meta {
  margin-top: 6px;
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: var(--color-text-secondary);
}

.model-card__tags {
  display: flex;
  gap: 8px;
  align-items: flex-start;
}

.model-card__details {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.detail-item {
  padding: 12px 14px;
  border-radius: 14px;
  background: rgba(248, 250, 255, 0.92);
}

.detail-label {
  display: block;
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--color-text-secondary);
  text-transform: uppercase;
}

.detail-value {
  display: block;
  margin-top: 6px;
  font-size: 13px;
  color: var(--color-text-primary);
  word-break: break-all;
}

.model-card__alert {
  margin-top: 14px;
}

.model-card__actions {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 10px;
}

@media (max-width: 960px) {
  .model-card {
    grid-template-columns: 1fr;
  }

  .model-card__details {
    grid-template-columns: 1fr;
  }

  .model-card__actions {
    flex-direction: row;
    flex-wrap: wrap;
  }
}
</style>
