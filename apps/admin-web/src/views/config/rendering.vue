<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">渲染策略配置</h1>
        <div class="page-subtitle">控制队列模式、AI 渲染模式和任务过期节奏，保存前会进行二次确认。</div>
      </div>
      <div class="filter-bar">
        <el-button @click="goConfig('/config/quota')">免费额度</el-button>
        <el-button @click="goConfig('/config/feature-flags')">运营开关</el-button>
        <el-button @click="goConfig('/config/ai-providers')">AI 供应商</el-button>
        <el-button @click="goConfig('/config/kujiale')">酷家乐接入</el-button>
        <el-button type="primary" :loading="loading" @click="loadConfig">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="warning" show-icon :closable="false" />

    <div v-loading="loading" class="content-panel config-panel">
      <div class="panel-heading">
        <div class="panel-title">渲染参数</div>
        <el-tag effect="plain" type="info">system_default</el-tag>
      </div>
      <el-form label-position="top" class="config-form">
        <el-form-item label="任务队列后端">
          <el-segmented v-model="form.render_job_queue_backend" :options="queueOptions" />
        </el-form-item>
        <el-form-item label="AI 渲染模式">
          <el-segmented v-model="form.ai_renderer_mode" :options="rendererOptions" />
        </el-form-item>
        <el-form-item label="任务过期分钟数">
          <el-input-number v-model="form.render_job_expire_after_minutes" :min="5" :max="240" controls-position="right" />
        </el-form-item>
        <el-form-item label="过期扫描间隔秒数">
          <el-input-number
            v-model="form.render_job_expiry_check_interval_seconds"
            :min="30"
            :max="3600"
            controls-position="right"
          />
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
  getAdminRenderingConfig,
  getErrorMessage,
  updateAdminRenderingConfig,
  type AdminRenderingConfig,
} from "../../api/client";

const router = useRouter();
const config = ref<AdminRenderingConfig | null>(null);
const loading = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const queueOptions = ["noop", "inline", "celery"];
const rendererOptions = ["mock", "openai"];
const form = reactive({
  ai_renderer_mode: "mock" as AdminRenderingConfig["ai_renderer_mode"],
  render_job_expire_after_minutes: 30,
  render_job_expiry_check_interval_seconds: 300,
  render_job_queue_backend: "noop" as AdminRenderingConfig["render_job_queue_backend"],
});

function syncForm(nextConfig: AdminRenderingConfig): void {
  config.value = nextConfig;
  form.ai_renderer_mode = nextConfig.ai_renderer_mode;
  form.render_job_expire_after_minutes = nextConfig.render_job_expire_after_minutes;
  form.render_job_expiry_check_interval_seconds =
    nextConfig.render_job_expiry_check_interval_seconds;
  form.render_job_queue_backend = nextConfig.render_job_queue_backend;
}

function goConfig(path: string): void {
  void router.push(path);
}

async function loadConfig(): Promise<void> {
  loading.value = true;
  errorMessage.value = "";

  try {
    syncForm(await getAdminRenderingConfig());
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "渲染策略配置加载失败");
  } finally {
    loading.value = false;
  }
}

async function saveConfig(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "保存渲染策略配置将影响任务调度、过期判断和 AI 渲染成本。",
      "二次确认",
      { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }

  saving.value = true;

  try {
    syncForm(await updateAdminRenderingConfig({ ...form }));
    ElMessage.success("渲染策略配置已保存");
  } catch (error) {
    ElMessage.error(getErrorMessage(error, "渲染策略配置保存失败"));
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
  max-width: 860px;
}

.config-form {
  max-width: 560px;
}
</style>
