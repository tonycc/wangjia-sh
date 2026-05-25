<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">AI 供应商配置</h1>
        <div class="page-subtitle">管理模型参数、密钥状态和测试连接，保存前会进行二次确认。</div>
      </div>
      <div class="filter-bar">
        <el-button @click="goConfig('/config/quota')">免费额度</el-button>
        <el-button @click="goConfig('/config/rendering')">渲染策略</el-button>
        <el-button @click="goConfig('/config/feature-flags')">运营开关</el-button>
        <el-button @click="goConfig('/config/kujiale')">酷家乐接入</el-button>
        <el-button type="primary" :loading="loading" @click="loadConfig">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div v-loading="loading" class="content-panel config-panel">
      <div class="panel-heading">
        <div class="panel-title">AI 供应商</div>
        <el-tag effect="plain" :type="config?.api_key_configured ? 'success' : 'warning'">
          密钥状态：{{ getStatusText(config?.api_key_configured) }}
        </el-tag>
      </div>

      <el-form label-position="top" class="config-form">
        <el-form-item label="AI 渲染模式">
          <el-segmented v-model="form.ai_renderer_mode" :options="rendererOptions" />
        </el-form-item>
        <el-form-item label="Base URL">
          <el-input v-model.trim="form.openai_base_url" />
        </el-form-item>
        <el-form-item label="模型">
          <el-input v-model.trim="form.openai_image_model" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="图片尺寸">
            <el-input v-model.trim="form.openai_image_size" />
          </el-form-item>
          <el-form-item label="质量">
            <el-segmented v-model="form.openai_image_quality" :options="qualityOptions" />
          </el-form-item>
          <el-form-item label="输出格式">
            <el-segmented v-model="form.openai_image_output_format" :options="formatOptions" />
          </el-form-item>
          <el-form-item label="超时秒数">
            <el-input-number
              v-model="form.openai_request_timeout_seconds"
              :min="1"
              :max="600"
              controls-position="right"
            />
          </el-form-item>
        </div>
        <el-form-item label="API Key 重置">
          <el-input
            v-model.trim="form.apiKeyInput"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="留空则保持当前密钥状态"
          />
        </el-form-item>
        <el-form-item class="button-row">
          <el-button type="primary" :loading="saving" @click="saveConfig">保存配置</el-button>
          <el-button :loading="testing" @click="testConnection">测试连接</el-button>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="testResult"
        class="test-result"
        :title="testResult.message"
        :type="testResult.success ? 'success' : 'warning'"
        show-icon
        :closable="false"
      />
    </div>
  </section>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import {
  getAdminAiProviderConfig,
  getErrorMessage,
  testAdminAiProviderConfig,
  updateAdminAiProviderConfig,
  type AdminAiProviderConfig,
  type ProviderConnectionTestResult,
  type UpdateAdminAiProviderConfigRequest,
} from "../../api/client";

const router = useRouter();
const config = ref<AdminAiProviderConfig | null>(null);
const testResult = ref<ProviderConnectionTestResult | null>(null);
const loading = ref(false);
const saving = ref(false);
const testing = ref(false);
const errorMessage = ref("");
const rendererOptions = ["mock", "openai"];
const qualityOptions = ["low", "medium", "high"];
const formatOptions = ["jpeg", "png", "webp"];
const form = reactive({
  ai_renderer_mode: "mock" as AdminAiProviderConfig["ai_renderer_mode"],
  apiKeyInput: "",
  openai_base_url: "",
  openai_image_model: "",
  openai_image_output_format: "jpeg" as AdminAiProviderConfig["openai_image_output_format"],
  openai_image_quality: "low",
  openai_image_size: "1024x1024",
  openai_request_timeout_seconds: 120,
});

function syncForm(nextConfig: AdminAiProviderConfig): void {
  config.value = nextConfig;
  form.ai_renderer_mode = nextConfig.ai_renderer_mode;
  form.openai_base_url = nextConfig.openai_base_url;
  form.openai_image_model = nextConfig.openai_image_model;
  form.openai_image_size = nextConfig.openai_image_size;
  form.openai_image_quality = nextConfig.openai_image_quality;
  form.openai_image_output_format = nextConfig.openai_image_output_format;
  form.openai_request_timeout_seconds = nextConfig.openai_request_timeout_seconds;
  form.apiKeyInput = "";
}

function getStatusText(configured: boolean | undefined): string {
  return configured ? "已配置" : "未配置";
}

function goConfig(path: string): void {
  void router.push(path);
}

async function loadConfig(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";
  testResult.value = null;

  try {
    syncForm(await getAdminAiProviderConfig());
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "AI 供应商配置加载失败");
  } finally {
    loading.value = false;
  }
}

async function saveConfig(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "保存 AI 供应商配置将影响后续渲染调用和成本。",
      "二次确认",
      { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }

  saving.value = true;
  testResult.value = null;

  const body: UpdateAdminAiProviderConfigRequest = {
    ai_renderer_mode: form.ai_renderer_mode,
    openai_base_url: form.openai_base_url,
    openai_image_model: form.openai_image_model,
    openai_image_output_format: form.openai_image_output_format,
    openai_image_quality: form.openai_image_quality,
    openai_image_size: form.openai_image_size,
    openai_request_timeout_seconds: form.openai_request_timeout_seconds,
  };
  if (form.apiKeyInput) {
    body.api_key = form.apiKeyInput;
  }

  try {
    syncForm(await updateAdminAiProviderConfig(body));
    ElMessage.success("AI 供应商配置已保存");
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "AI 供应商配置保存失败"));
  } finally {
    saving.value = false;
  }
}

async function testConnection(): Promise<void> {
  testing.value = true;

  try {
    testResult.value = await testAdminAiProviderConfig();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "AI 供应商测试连接失败"));
  } finally {
    testing.value = false;
  }
}

onMounted(() => {
  void loadConfig();
});
</script>

<style scoped>
.config-panel {
  max-width: 980px;
}

.config-form {
  max-width: 720px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}

.button-row :deep(.el-form-item__content) {
  gap: 10px;
}

.test-result {
  margin-top: 14px;
}
</style>
