<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">酷家乐接入配置</h1>
        <div class="page-subtitle">管理 mock/real 模式、密钥状态和测试连接，保存前会进行二次确认。</div>
      </div>
      <div class="filter-bar">
        <el-button @click="goConfig('/config/quota')">免费额度</el-button>
        <el-button @click="goConfig('/config/rendering')">渲染策略</el-button>
        <el-button @click="goConfig('/config/feature-flags')">运营开关</el-button>
        <el-button @click="goConfig('/config/ai-providers')">AI 供应商</el-button>
        <el-button type="primary" :loading="loading" @click="loadConfig">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div v-loading="loading" class="content-panel config-panel">
      <div class="panel-heading">
        <div class="panel-title">酷家乐接入</div>
        <div class="key-tags">
          <el-tag effect="plain" :type="appKeyConfigured ? 'success' : 'warning'">
            App Key：{{ getStatusText(appKeyConfigured) }}
          </el-tag>
          <el-tag effect="plain" :type="appSecretConfigured ? 'success' : 'warning'">
            App Secret：{{ getStatusText(appSecretConfigured) }}
          </el-tag>
        </div>
      </div>

      <el-form label-position="top" class="config-form">
        <el-form-item label="酷家乐模式">
          <el-segmented v-model="form.kujiale_mode" :options="modeOptions" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="App Key 重置">
            <el-input
              v-model.trim="form.appKeyInput"
              type="password"
              show-password
              autocomplete="new-password"
              placeholder="留空则保持当前状态"
            />
          </el-form-item>
          <el-form-item label="App Secret 重置">
            <el-input
              v-model.trim="form.appSecretInput"
              type="password"
              show-password
              autocomplete="new-password"
              placeholder="留空则保持当前状态"
            />
          </el-form-item>
        </div>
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
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import {
  getAdminKujialeConfig,
  getErrorMessage,
  testAdminKujialeConfig,
  updateAdminKujialeConfig,
  type AdminKujialeConfig,
  type ProviderConnectionTestResult,
  type UpdateAdminKujialeConfigRequest,
} from "../../api/client";

const router = useRouter();
const config = ref<AdminKujialeConfig | null>(null);
const testResult = ref<ProviderConnectionTestResult | null>(null);
const loading = ref(false);
const saving = ref(false);
const testing = ref(false);
const errorMessage = ref("");
const modeOptions = ["mock", "real"];
const form = reactive({
  appKeyInput: "",
  appSecretInput: "",
  kujiale_mode: "mock" as AdminKujialeConfig["kujiale_mode"],
});
const appKeyConfigured = computed(() => Boolean(config.value?.app_key_configured));
const appSecretConfigured = computed(() => Boolean(config.value?.app_secret_configured));

function syncForm(nextConfig: AdminKujialeConfig): void {
  config.value = nextConfig;
  form.kujiale_mode = nextConfig.kujiale_mode;
  form.appKeyInput = "";
  form.appSecretInput = "";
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
    syncForm(await getAdminKujialeConfig());
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "酷家乐接入配置加载失败");
  } finally {
    loading.value = false;
  }
}

async function saveConfig(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "保存酷家乐接入配置将影响户型检索和结构数据获取。",
      "二次确认",
      { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }

  saving.value = true;
  testResult.value = null;

  const body: UpdateAdminKujialeConfigRequest = {
    kujiale_mode: form.kujiale_mode,
  };
  if (form.appKeyInput) {
    body.app_key = form.appKeyInput;
  }
  if (form.appSecretInput) {
    body.app_secret = form.appSecretInput;
  }

  try {
    syncForm(await updateAdminKujialeConfig(body));
    ElMessage.success("酷家乐接入配置已保存");
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "酷家乐接入配置保存失败"));
  } finally {
    saving.value = false;
  }
}

async function testConnection(): Promise<void> {
  testing.value = true;

  try {
    testResult.value = await testAdminKujialeConfig();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "酷家乐测试连接失败"));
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
  max-width: 860px;
}

.config-form {
  max-width: 680px;
}

.key-tags,
.button-row :deep(.el-form-item__content) {
  display: flex;
  align-items: center;
  gap: 10px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}

.test-result {
  margin-top: 14px;
}
</style>
