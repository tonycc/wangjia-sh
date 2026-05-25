<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">运营开关配置</h1>
        <div class="page-subtitle">控制咨询线索、失败重试和微信订阅通知入口，保存前会进行二次确认。</div>
      </div>
      <div class="filter-bar">
        <el-button @click="goConfig('/config/quota')">免费额度</el-button>
        <el-button @click="goConfig('/config/rendering')">渲染策略</el-button>
        <el-button @click="goConfig('/config/ai-providers')">AI 供应商</el-button>
        <el-button @click="goConfig('/config/kujiale')">酷家乐接入</el-button>
        <el-button type="primary" :loading="loading" @click="loadConfig">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div v-loading="loading" class="content-panel config-panel">
      <div class="panel-heading">
        <div class="panel-title">功能开关</div>
        <el-tag effect="plain" type="info">system_default</el-tag>
      </div>
      <el-form label-position="top" class="config-form">
        <el-form-item label="咨询线索入口">
          <el-switch v-model="form.consult_lead_enabled" />
        </el-form-item>
        <el-form-item label="失败场景重试">
          <el-switch v-model="form.render_retry_enabled" />
        </el-form-item>
        <el-form-item label="微信订阅通知">
          <el-switch v-model="form.wechat_subscribe_message_enabled" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="saving" @click="saveConfig">保存配置</el-button>
        </el-form-item>
      </el-form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import {
  getAdminFeatureFlagsConfig,
  getErrorMessage,
  updateAdminFeatureFlagsConfig,
  type AdminFeatureFlagsConfig,
} from "../../api/client";

const router = useRouter();
const config = ref<AdminFeatureFlagsConfig | null>(null);
const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const form = reactive({
  consult_lead_enabled: true,
  render_retry_enabled: true,
  wechat_subscribe_message_enabled: false,
});

function syncForm(nextConfig: AdminFeatureFlagsConfig): void {
  config.value = nextConfig;
  form.consult_lead_enabled = nextConfig.consult_lead_enabled;
  form.render_retry_enabled = nextConfig.render_retry_enabled;
  form.wechat_subscribe_message_enabled = nextConfig.wechat_subscribe_message_enabled;
}

function goConfig(path: string): void {
  void router.push(path);
}

async function loadConfig(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    syncForm(await getAdminFeatureFlagsConfig());
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "运营开关配置加载失败");
  } finally {
    loading.value = false;
  }
}

async function saveConfig(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "保存运营开关配置将影响小程序入口和用户通知行为。",
      "二次确认",
      { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }

  saving.value = true;

  try {
    syncForm(await updateAdminFeatureFlagsConfig({ ...form }));
    ElMessage.success("运营开关配置已保存");
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "运营开关配置保存失败"));
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void loadConfig();
});
</script>

<style scoped>
.config-panel {
  max-width: 760px;
}

.config-form {
  max-width: 420px;
}
</style>
