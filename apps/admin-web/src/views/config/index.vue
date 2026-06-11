<template>
  <section class="ops-page">
    <div class="ops-toolbar">
      <div>
        <h1 class="page-title">运营配置</h1>
        <div class="page-subtitle">管理系统参数、AI 供应商、渲染策略和小程序配置。</div>
      </div>
    </div>

    <div class="config-layout">
      <nav class="config-subnav">
        <a
          v-for="item in navItems" :key="item.key"
          class="subnav-item"
          :class="{ active: activeNav === item.key }"
          @click="activeNav = item.key"
        >{{ item.label }}</a>
      </nav>

      <div class="config-body">
        <!-- Quota -->
        <div v-if="activeNav === 'quota'" v-loading="quotaLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">用量配额</div>
              <div class="status-note">默认租户的每日免费渲染额度。</div>
            </div>
            <el-tag effect="plain" type="info">system_default</el-tag>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item label="每日免费渲染次数">
              <el-input-number v-model="quotaForm.daily_free_quota" :min="0" :max="20" controls-position="right" />
            </el-form-item>
            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadQuota">重置</el-button>
                <el-button type="primary" :loading="quotaSaving" @click="saveQuota">保存配置</el-button>
              </div>
            </el-form-item>
          </el-form>
        </div>

        <!-- AI Providers -->
        <div v-if="activeNav === 'ai-providers'" v-loading="aiLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">AI 供应商</div>
              <div class="status-note">管理模型参数、密钥状态和测试连接。</div>
            </div>
            <el-tag effect="plain" :type="aiConfig?.api_key_configured ? 'success' : 'warning'">
              密钥：{{ aiConfig?.api_key_configured ? '已配置' : '未配置' }}
            </el-tag>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item label="AI 渲染模式">
              <el-tag type="success" effect="plain">{{ aiForm.ai_renderer_mode }}</el-tag>
            </el-form-item>
            <el-form-item label="Base URL">
              <el-input v-model.trim="aiForm.openai_base_url" />
            </el-form-item>
            <el-form-item label="模型">
              <el-input v-model.trim="aiForm.openai_image_model" />
            </el-form-item>
            <div class="form-grid">
              <el-form-item label="图片尺寸">
                <el-input v-model.trim="aiForm.openai_image_size" />
              </el-form-item>
              <el-form-item label="质量">
                <el-segmented v-model="aiForm.openai_image_quality" :options="['low', 'medium', 'high']" />
              </el-form-item>
              <el-form-item label="输出格式">
                <el-segmented v-model="aiForm.openai_image_output_format" :options="['jpeg', 'png', 'webp']" />
              </el-form-item>
              <el-form-item label="超时秒数">
                <el-input-number v-model="aiForm.openai_request_timeout_seconds" :min="1" :max="600" controls-position="right" />
              </el-form-item>
            </div>
            <el-form-item label="API Key 重置">
              <el-input v-model.trim="aiForm.apiKeyInput" type="password" show-password autocomplete="new-password" placeholder="留空则保持当前密钥状态" />
            </el-form-item>
            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadAi">重置</el-button>
                <el-button type="primary" :loading="aiSaving" @click="saveAi">保存配置</el-button>
                <el-button :loading="aiTesting" @click="testAi">测试连接</el-button>
              </div>
            </el-form-item>
          </el-form>
          <el-alert v-if="aiTestResult" class="test-result" :title="aiTestResult.message" :type="aiTestResult.success ? 'success' : 'warning'" show-icon :closable="false" />
        </div>

        <!-- Rendering -->
        <div v-if="activeNav === 'rendering'" v-loading="renderingLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">渲染参数</div>
              <div class="status-note">任务过期和调度参数配置。</div>
            </div>
            <el-tag effect="plain" type="info">system_default</el-tag>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item label="任务队列后端">
              <el-tag type="success" effect="plain">{{ renderingForm.render_job_queue_backend }}</el-tag>
            </el-form-item>
            <el-form-item label="AI 渲染模式">
              <el-tag type="success" effect="plain">{{ renderingForm.ai_renderer_mode }}</el-tag>
            </el-form-item>
            <el-form-item label="任务过期分钟数">
              <el-input-number v-model="renderingForm.render_job_expire_after_minutes" :min="5" :max="240" controls-position="right" />
            </el-form-item>
            <el-form-item label="过期扫描间隔秒数">
              <el-input-number v-model="renderingForm.render_job_expiry_check_interval_seconds" :min="30" :max="3600" controls-position="right" />
            </el-form-item>
            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadRendering">重置</el-button>
                <el-button type="primary" :loading="renderingSaving" @click="saveRendering">保存配置</el-button>
              </div>
            </el-form-item>
          </el-form>
        </div>

        <!-- Feature Flags -->
        <div v-if="activeNav === 'feature-flags'" v-loading="flagsLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">运营开关</div>
              <div class="status-note">控制小程序入口和用户通知行为。</div>
            </div>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item label="咨询线索入口">
              <el-switch v-model="flagsForm.consult_lead_enabled" />
            </el-form-item>
            <el-form-item label="失败场景重试">
              <el-switch v-model="flagsForm.render_retry_enabled" />
            </el-form-item>
            <el-form-item label="微信订阅通知">
              <el-switch v-model="flagsForm.wechat_subscribe_message_enabled" />
            </el-form-item>
            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadFlags">重置</el-button>
                <el-button type="primary" :loading="flagsSaving" @click="saveFlags">保存配置</el-button>
              </div>
            </el-form-item>
          </el-form>
        </div>

        <!-- Kujiale -->
        <div v-if="activeNav === 'kujiale'" v-loading="kujialeLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">酷家乐接入</div>
              <div class="status-note">管理 mock/real 模式和密钥配置。</div>
            </div>
            <div class="key-tags">
              <el-tag effect="plain" :type="kujialeConfig?.app_key_configured ? 'success' : 'warning'">
                App Key：{{ kujialeConfig?.app_key_configured ? '已配置' : '未配置' }}
              </el-tag>
              <el-tag effect="plain" :type="kujialeConfig?.app_secret_configured ? 'success' : 'warning'">
                App Secret：{{ kujialeConfig?.app_secret_configured ? '已配置' : '未配置' }}
              </el-tag>
            </div>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item label="酷家乐模式">
              <el-segmented v-model="kujialeForm.kujiale_mode" :options="['mock', 'real']" />
            </el-form-item>
            <div class="form-grid">
              <el-form-item label="App Key 重置">
                <el-input v-model.trim="kujialeForm.appKeyInput" type="password" show-password autocomplete="new-password" placeholder="留空则保持当前状态" />
              </el-form-item>
              <el-form-item label="App Secret 重置">
                <el-input v-model.trim="kujialeForm.appSecretInput" type="password" show-password autocomplete="new-password" placeholder="留空则保持当前状态" />
              </el-form-item>
            </div>
            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadKujiale">重置</el-button>
                <el-button type="primary" :loading="kujialeSaving" @click="saveKujiale">保存配置</el-button>
                <el-button :loading="kujialeTesting" @click="testKujiale">测试连接</el-button>
              </div>
            </el-form-item>
          </el-form>
          <el-alert v-if="kujialeTestResult" class="test-result" :title="kujialeTestResult.message" :type="kujialeTestResult.success ? 'success' : 'warning'" show-icon :closable="false" />
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";

import {
  getAdminAiProviderConfig, getAdminFeatureFlagsConfig, getAdminKujialeConfig,
  getAdminQuotaConfig, getAdminRenderingConfig, getErrorMessage,
  testAdminAiProviderConfig, testAdminKujialeConfig,
  updateAdminAiProviderConfig, updateAdminFeatureFlagsConfig,
  updateAdminKujialeConfig, updateAdminQuotaConfig, updateAdminRenderingConfig,
  type AdminAiProviderConfig, type AdminFeatureFlagsConfig, type AdminKujialeConfig,
  type ProviderConnectionTestResult,
  type UpdateAdminAiProviderConfigRequest,
  type UpdateAdminKujialeConfigRequest,
} from "../../api/client";

const activeNav = ref("quota");

const navItems = [
  { key: "quota", label: "用量配额" },
  { key: "ai-providers", label: "AI 供应商" },
  { key: "rendering", label: "渲染参数" },
  { key: "feature-flags", label: "运营开关" },
  { key: "kujiale", label: "酷家乐接入" },
];

// ---- Quota ----
const quotaLoading = ref(false), quotaSaving = ref(false);
const quotaForm = reactive({ daily_free_quota: 1 });

async function loadQuota() {
  quotaLoading.value = true;
  try { const c = await getAdminQuotaConfig(); quotaForm.daily_free_quota = c.daily_free_quota; } catch {}
  quotaLoading.value = false;
}
async function saveQuota() {
  try { await ElMessageBox.confirm("保存免费额度配置将影响用户每日可创建渲染任务次数。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  quotaSaving.value = true;
  try { await updateAdminQuotaConfig({ daily_free_quota: quotaForm.daily_free_quota }); ElMessage.success("已保存"); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  quotaSaving.value = false;
}

// ---- AI Providers ----
const aiLoading = ref(false), aiSaving = ref(false), aiTesting = ref(false);
const aiConfig = ref<AdminAiProviderConfig | null>(null);
const aiTestResult = ref<ProviderConnectionTestResult | null>(null);
const aiForm = reactive({
  ai_renderer_mode: "openai" as string, apiKeyInput: "", openai_base_url: "",
  openai_image_model: "", openai_image_output_format: "jpeg" as string,
  openai_image_quality: "low", openai_image_size: "1024x1024", openai_request_timeout_seconds: 120,
});

async function loadAi() {
  aiLoading.value = true; aiTestResult.value = null;
  try { const c = await getAdminAiProviderConfig();
    aiConfig.value = c; aiForm.ai_renderer_mode = c.ai_renderer_mode;
    aiForm.openai_base_url = c.openai_base_url; aiForm.openai_image_model = c.openai_image_model;
    aiForm.openai_image_size = c.openai_image_size; aiForm.openai_image_quality = c.openai_image_quality;
    aiForm.openai_image_output_format = c.openai_image_output_format;
    aiForm.openai_request_timeout_seconds = c.openai_request_timeout_seconds; aiForm.apiKeyInput = "";
  } catch {}
  aiLoading.value = false;
}
async function saveAi() {
  try { await ElMessageBox.confirm("保存 AI 供应商配置将影响后续渲染调用和成本。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  aiSaving.value = true; aiTestResult.value = null;
  const body: UpdateAdminAiProviderConfigRequest = {
    ai_renderer_mode: aiForm.ai_renderer_mode, openai_base_url: aiForm.openai_base_url,
    openai_image_model: aiForm.openai_image_model, openai_image_output_format: aiForm.openai_image_output_format,
    openai_image_quality: aiForm.openai_image_quality, openai_image_size: aiForm.openai_image_size,
    openai_request_timeout_seconds: aiForm.openai_request_timeout_seconds,
  };
  if (aiForm.apiKeyInput) body.api_key = aiForm.apiKeyInput;
  try { await updateAdminAiProviderConfig(body); ElMessage.success("已保存"); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  aiSaving.value = false;
}
async function testAi() {
  aiTesting.value = true;
  try { aiTestResult.value = await testAdminAiProviderConfig(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  aiTesting.value = false;
}

// ---- Rendering ----
const renderingLoading = ref(false), renderingSaving = ref(false);
const renderingForm = reactive({
  ai_renderer_mode: "openai" as string, render_job_expire_after_minutes: 30,
  render_job_expiry_check_interval_seconds: 300, render_job_queue_backend: "celery" as string,
});

async function loadRendering() {
  renderingLoading.value = true;
  try { const c = await getAdminRenderingConfig();
    renderingForm.ai_renderer_mode = c.ai_renderer_mode;
    renderingForm.render_job_expire_after_minutes = c.render_job_expire_after_minutes;
    renderingForm.render_job_expiry_check_interval_seconds = c.render_job_expiry_check_interval_seconds;
    renderingForm.render_job_queue_backend = c.render_job_queue_backend;
  } catch {}
  renderingLoading.value = false;
}
async function saveRendering() {
  try { await ElMessageBox.confirm("保存渲染策略配置将影响任务调度和过期判断。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  renderingSaving.value = true;
  try { await updateAdminRenderingConfig({ render_job_expire_after_minutes: renderingForm.render_job_expire_after_minutes, render_job_expiry_check_interval_seconds: renderingForm.render_job_expiry_check_interval_seconds }); ElMessage.success("已保存"); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  renderingSaving.value = false;
}

// ---- Feature Flags ----
const flagsLoading = ref(false), flagsSaving = ref(false);
const flagsForm = reactive({ consult_lead_enabled: true, render_retry_enabled: true, wechat_subscribe_message_enabled: false });

async function loadFlags() {
  flagsLoading.value = true;
  try { const c = await getAdminFeatureFlagsConfig();
    flagsForm.consult_lead_enabled = c.consult_lead_enabled;
    flagsForm.render_retry_enabled = c.render_retry_enabled;
    flagsForm.wechat_subscribe_message_enabled = c.wechat_subscribe_message_enabled;
  } catch {}
  flagsLoading.value = false;
}
async function saveFlags() {
  try { await ElMessageBox.confirm("保存运营开关配置将影响小程序入口和用户通知。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  flagsSaving.value = true;
  try { await updateAdminFeatureFlagsConfig({ ...flagsForm }); ElMessage.success("已保存"); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  flagsSaving.value = false;
}

// ---- Kujiale ----
const kujialeLoading = ref(false), kujialeSaving = ref(false), kujialeTesting = ref(false);
const kujialeConfig = ref<AdminKujialeConfig | null>(null);
const kujialeTestResult = ref<ProviderConnectionTestResult | null>(null);
const kujialeForm = reactive({ appKeyInput: "", appSecretInput: "", kujiale_mode: "mock" as string });

async function loadKujiale() {
  kujialeLoading.value = true; kujialeTestResult.value = null;
  try { const c = await getAdminKujialeConfig();
    kujialeConfig.value = c; kujialeForm.kujiale_mode = c.kujiale_mode;
    kujialeForm.appKeyInput = ""; kujialeForm.appSecretInput = "";
  } catch {}
  kujialeLoading.value = false;
}
async function saveKujiale() {
  try { await ElMessageBox.confirm("保存酷家乐接入配置将影响户型检索和结构数据获取。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  kujialeSaving.value = true; kujialeTestResult.value = null;
  const body: UpdateAdminKujialeConfigRequest = { kujiale_mode: kujialeForm.kujiale_mode };
  if (kujialeForm.appKeyInput) body.app_key = kujialeForm.appKeyInput;
  if (kujialeForm.appSecretInput) body.app_secret = kujialeForm.appSecretInput;
  try { await updateAdminKujialeConfig(body); ElMessage.success("已保存"); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  kujialeSaving.value = false;
}
async function testKujiale() {
  kujialeTesting.value = true;
  try { kujialeTestResult.value = await testAdminKujialeConfig(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  kujialeTesting.value = false;
}

onMounted(() => { void loadQuota(); });
</script>

<style scoped>
.config-layout { display: flex; gap: 20px; }

.config-subnav {
  width: 160px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.subnav-item {
  padding: 8px 14px;
  font-size: 13px;
  color: var(--color-text-secondary);
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.1s, color 0.1s;
}
.subnav-item:hover { background: var(--color-bg-subtle); color: var(--color-text-primary); }
.subnav-item.active { background: var(--color-primary-light); color: var(--color-primary); }

.config-body { flex: 1; min-width: 0; }

.config-panel { max-width: 800px; }
.config-form { max-width: 560px; }

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}

.form-actions { display: flex; gap: 10px; }

.key-tags { display: flex; gap: 8px; }

.test-result { margin-top: 14px; }
</style>
