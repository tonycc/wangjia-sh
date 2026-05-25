<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">免费额度配置</h1>
        <div class="page-subtitle">默认租户的每日免费渲染额度，保存前会进行二次确认。</div>
      </div>
      <div class="filter-bar">
        <el-button @click="goConfig('/config/rendering')">渲染策略</el-button>
        <el-button @click="goConfig('/config/feature-flags')">运营开关</el-button>
        <el-button @click="goConfig('/config/ai-providers')">AI 供应商</el-button>
        <el-button @click="goConfig('/config/kujiale')">酷家乐接入</el-button>
        <el-button type="primary" :loading="loading" @click="loadConfig">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div v-loading="loading" class="content-panel config-panel">
      <div class="panel-heading">
        <div class="panel-title">额度参数</div>
        <el-tag effect="plain" type="info">system_default</el-tag>
      </div>
      <el-form label-position="top" class="config-form">
        <el-form-item label="每日免费渲染次数">
          <el-input-number v-model="form.daily_free_quota" :min="0" :max="20" controls-position="right" />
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
  getAdminQuotaConfig,
  getErrorMessage,
  updateAdminQuotaConfig,
  type AdminQuotaConfig,
} from "../../api/client";

const router = useRouter();
const config = ref<AdminQuotaConfig | null>(null);
const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const form = reactive({
  daily_free_quota: 1,
});

function syncForm(nextConfig: AdminQuotaConfig): void {
  config.value = nextConfig;
  form.daily_free_quota = nextConfig.daily_free_quota;
}

function goConfig(path: string): void {
  void router.push(path);
}

async function loadConfig(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    syncForm(await getAdminQuotaConfig());
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "免费额度配置加载失败");
  } finally {
    loading.value = false;
  }
}

async function saveConfig(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "保存免费额度配置将影响用户每日可创建渲染任务次数。",
      "二次确认",
      { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }

  saving.value = true;

  try {
    syncForm(await updateAdminQuotaConfig({ daily_free_quota: form.daily_free_quota }));
    ElMessage.success("免费额度配置已保存");
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "免费额度配置保存失败"));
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
  max-width: 360px;
}
</style>
