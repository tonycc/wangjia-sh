<template>
  <section class="ops-page">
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
            <el-form-item>
              <template #label>每日免费渲染次数 <SrcTag :fields="quotaConfig?.customized_fields" name="daily_free_quota" /></template>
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
              <div class="status-note">管理渲染供应商、模型参数与密钥。</div>
            </div>
            <div class="key-tags">
              <el-tag effect="plain" :type="aiConfig?.api_key_configured ? 'success' : 'warning'">
                OpenAI：{{ aiConfig?.api_key_configured ? '已配置' : '未配置' }}
              </el-tag>
              <el-tag effect="plain" :type="aiConfig?.wanxiang_api_key_configured ? 'success' : 'warning'">
                万相：{{ aiConfig?.wanxiang_api_key_configured ? '已配置' : '未配置' }}
              </el-tag>
            </div>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item>
              <template #label>渲染供应商 <SrcTag :fields="aiConfig?.customized_fields" name="ai_render_provider" /></template>
              <el-segmented v-model="aiForm.ai_render_provider" :options="['openai', 'wanxiang']" @change="onProviderChange" />
            </el-form-item>

            <!-- OpenAI 页签 -->
            <template v-if="aiForm.ai_render_provider === 'openai'">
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
              <el-form-item label="OpenAI 密钥重置">
                <el-input v-model.trim="aiForm.apiKeyInput" type="password" show-password autocomplete="new-password" :placeholder="aiConfig?.api_key_masked ? ('当前 ' + aiConfig.api_key_masked + '，留空则保持不变') : (aiConfig?.api_key_configured ? '已配置，留空则保持不变' : '未配置，请输入 OpenAI 密钥')">
                  <template v-if="aiConfig?.api_key_configured" #append>
                    <el-button @click="clearSecret('ai-providers', 'openai_api_key', loadAi)">清除</el-button>
                  </template>
                </el-input>
              </el-form-item>
            </template>

            <!-- 万相 页签 -->
            <template v-if="aiForm.ai_render_provider === 'wanxiang'">
              <el-form-item label="万相密钥重置">
                <el-input v-model.trim="aiForm.wanxiangApiKeyInput" type="password" show-password autocomplete="new-password" :placeholder="aiConfig?.wanxiang_api_key_masked ? ('当前 ' + aiConfig.wanxiang_api_key_masked + '，留空则保持不变') : (aiConfig?.wanxiang_api_key_configured ? '已配置，留空则保持不变' : '未配置，请输入万相密钥')">
                  <template v-if="aiConfig?.wanxiang_api_key_configured" #append>
                    <el-button @click="clearSecret('ai-providers', 'wanxiang_api_key', loadAi)">清除</el-button>
                  </template>
                </el-input>
              </el-form-item>
              <el-form-item label="万相 Endpoint">
                <el-input v-model.trim="aiForm.wanxiang_endpoint" />
              </el-form-item>
              <div class="form-grid">
                <el-form-item label="万相模型">
                  <el-input v-model.trim="aiForm.wanxiang_model" />
                </el-form-item>
                <el-form-item label="万相图片尺寸">
                  <el-input v-model.trim="aiForm.wanxiang_image_size" />
                </el-form-item>
                <el-form-item label="万相超时秒数">
                  <el-input-number v-model="aiForm.wanxiang_request_timeout_seconds" :min="1" :max="600" controls-position="right" />
                </el-form-item>
              </div>
            </template>

            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadAi">重置</el-button>
                <el-button type="primary" :loading="aiSaving" @click="saveAi">保存配置</el-button>
                <el-button :loading="aiTesting" @click="testAi">基础连接测试</el-button>
                <el-button v-if="aiForm.ai_render_provider === 'wanxiang'" type="warning" :loading="aiGenerationTesting" @click="testAiGeneration">实际生成测试</el-button>
              </div>
            </el-form-item>
          </el-form>
          <el-alert v-if="aiTestResult" class="test-result" :title="aiTestResult.message" :type="aiTestResult.success ? 'success' : 'warning'" show-icon :closable="false" />
          <el-alert v-if="aiGenerationTestResult" class="test-result" :title="aiGenerationTestResult.message" :type="aiGenerationTestResult.success ? 'success' : 'warning'" show-icon :closable="false" />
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
            <el-form-item>
              <template #label>任务过期分钟数 <SrcTag :fields="renderingConfig?.customized_fields" name="render_job_expire_after_minutes" /></template>
              <el-input-number v-model="renderingForm.render_job_expire_after_minutes" :min="5" :max="240" controls-position="right" />
            </el-form-item>
            <el-form-item>
              <template #label>过期扫描间隔秒数 <SrcTag :fields="renderingConfig?.customized_fields" name="render_job_expiry_check_interval_seconds" /></template>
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
            <el-form-item>
              <template #label>咨询线索入口 <SrcTag :fields="flagsConfig?.customized_fields" name="consult_lead_enabled" /></template>
              <el-switch v-model="flagsForm.consult_lead_enabled" />
            </el-form-item>
            <el-form-item>
              <template #label>失败场景重试 <SrcTag :fields="flagsConfig?.customized_fields" name="render_retry_enabled" /></template>
              <el-switch v-model="flagsForm.render_retry_enabled" />
            </el-form-item>
            <el-form-item>
              <template #label>微信订阅通知 <SrcTag :fields="flagsConfig?.customized_fields" name="wechat_subscribe_message_enabled" /></template>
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
            <el-form-item>
              <template #label>酷家乐模式 <SrcTag :fields="kujialeConfig?.customized_fields" name="kujiale_mode" /></template>
              <el-segmented v-model="kujialeForm.kujiale_mode" :options="['mock', 'real']" />
            </el-form-item>
            <div class="form-grid">
              <el-form-item label="App Key 重置">
                <el-input v-model.trim="kujialeForm.appKeyInput" type="password" show-password autocomplete="new-password" :placeholder="kujialeConfig?.app_key_masked ? ('当前 ' + kujialeConfig.app_key_masked + '，留空则保持不变') : (kujialeConfig?.app_key_configured ? '已配置，留空则保持不变' : '未配置，请输入')">
                  <template v-if="kujialeConfig?.app_key_configured" #append>
                    <el-button @click="clearSecret('kujiale', 'kujiale_app_key', loadKujiale)">清除</el-button>
                  </template>
                </el-input>
              </el-form-item>
              <el-form-item label="App Secret 重置">
                <el-input v-model.trim="kujialeForm.appSecretInput" type="password" show-password autocomplete="new-password" :placeholder="kujialeConfig?.app_secret_masked ? ('当前 ' + kujialeConfig.app_secret_masked + '，留空则保持不变') : (kujialeConfig?.app_secret_configured ? '已配置，留空则保持不变' : '未配置，请输入')">
                  <template v-if="kujialeConfig?.app_secret_configured" #append>
                    <el-button @click="clearSecret('kujiale', 'kujiale_app_secret', loadKujiale)">清除</el-button>
                  </template>
                </el-input>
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

        <!-- WeChat -->
        <div v-if="activeNav === 'wechat'" v-loading="wechatLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">微信接入</div>
              <div class="status-note">小程序 AppID、密钥与订阅消息模板。</div>
            </div>
            <el-tag effect="plain" :type="wechatConfig?.app_secret_configured ? 'success' : 'warning'">
              App Secret：{{ wechatConfig?.app_secret_configured ? '已配置' : '未配置' }}
            </el-tag>
          </div>
          <el-form label-position="top" class="config-form">
            <el-form-item>
              <template #label>App ID <SrcTag :fields="wechatConfig?.customized_fields" name="wechat_app_id" /></template>
              <el-input v-model.trim="wechatForm.wechat_app_id" />
            </el-form-item>
            <el-form-item label="App Secret 重置">
              <el-input v-model.trim="wechatForm.appSecretInput" type="password" show-password autocomplete="new-password" :placeholder="wechatConfig?.app_secret_masked ? ('当前 ' + wechatConfig.app_secret_masked + '，留空则保持不变') : (wechatConfig?.app_secret_configured ? '已配置，留空则保持不变' : '未配置，请输入')">
                <template v-if="wechatConfig?.app_secret_configured" #append>
                  <el-button @click="clearSecret('wechat', 'wechat_app_secret', loadWechat)">清除</el-button>
                </template>
              </el-input>
            </el-form-item>
            <el-form-item>
              <template #label>订阅消息模板 ID <SrcTag :fields="wechatConfig?.customized_fields" name="wechat_subscribe_template_render_done" /></template>
              <el-input v-model.trim="wechatForm.wechat_subscribe_template_render_done" />
            </el-form-item>
            <el-form-item>
              <div class="form-actions">
                <el-button @click="loadWechat">重置</el-button>
                <el-button type="primary" :loading="wechatSaving" @click="saveWechat">保存配置</el-button>
              </div>
            </el-form-item>
          </el-form>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { h, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox, ElTag } from "element-plus";

import {
  getAdminAiProviderConfig, getAdminFeatureFlagsConfig, getAdminKujialeConfig,
  getAdminQuotaConfig, getAdminRenderingConfig, getAdminWechatConfig, getErrorMessage,
  testAdminAiProviderConfig, testAdminAiProviderGenerationConfig, testAdminKujialeConfig,
  updateAdminAiProviderConfig, updateAdminFeatureFlagsConfig,
  updateAdminKujialeConfig, updateAdminQuotaConfig, updateAdminRenderingConfig,
  updateAdminWechatConfig, resetAdminConfigFields,
  type AdminAiProviderConfig, type AdminFeatureFlagsConfig, type AdminKujialeConfig,
  type AdminQuotaConfig, type AdminRenderingConfig, type AdminWechatConfig,
  type ProviderConnectionTestResult,
  type UpdateAdminAiProviderConfigRequest,
  type UpdateAdminKujialeConfigRequest,
  type UpdateAdminWechatConfigRequest,
} from "../../api/client";

// 字段来源标签：在 customized_fields 中 → 已自定义，否则 → 默认
const SrcTag = (props: { fields?: string[]; name: string }) => {
  const custom = props.fields?.includes(props.name) ?? false;
  return h(
    ElTag,
    { size: "small", type: custom ? "warning" : "info", effect: "plain" },
    () => (custom ? "已自定义" : "默认"),
  );
};

const activeNav = ref("quota");

const navItems = [
  { key: "quota", label: "用量配额" },
  { key: "ai-providers", label: "AI 供应商" },
  { key: "rendering", label: "渲染参数" },
  { key: "feature-flags", label: "运营开关" },
  { key: "kujiale", label: "酷家乐接入" },
  { key: "wechat", label: "微信接入" },
];

// ---- Quota ----
const quotaLoading = ref(false), quotaSaving = ref(false);
const quotaConfig = ref<AdminQuotaConfig | null>(null);
const quotaForm = reactive({ daily_free_quota: 1 });

async function loadQuota() {
  quotaLoading.value = true;
  try { const c = await getAdminQuotaConfig(); quotaConfig.value = c; quotaForm.daily_free_quota = c.daily_free_quota; } catch {}
  quotaLoading.value = false;
}
async function saveQuota() {
  try { await ElMessageBox.confirm("保存免费额度配置将影响用户每日可创建渲染任务次数。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  quotaSaving.value = true;
  try { await updateAdminQuotaConfig({ daily_free_quota: quotaForm.daily_free_quota }); ElMessage.success("已保存"); await loadQuota(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  quotaSaving.value = false;
}

// ---- AI Providers ----
const aiLoading = ref(false), aiSaving = ref(false), aiTesting = ref(false), aiGenerationTesting = ref(false);
const aiConfig = ref<AdminAiProviderConfig | null>(null);
const aiTestResult = ref<ProviderConnectionTestResult | null>(null);
const aiGenerationTestResult = ref<ProviderConnectionTestResult | null>(null);
const aiForm = reactive({
  ai_render_provider: "openai", apiKeyInput: "", openai_base_url: "",
  openai_image_model: "", openai_image_output_format: "jpeg" as string,
  openai_image_quality: "low", openai_image_size: "1024x1024", openai_request_timeout_seconds: 120,
  wanxiangApiKeyInput: "", wanxiang_endpoint: "", wanxiang_model: "",
  wanxiang_image_size: "", wanxiang_request_timeout_seconds: 300,
});

async function loadAi() {
  aiLoading.value = true; aiTestResult.value = null; aiGenerationTestResult.value = null;
  try { const c = await getAdminAiProviderConfig();
    aiConfig.value = c;
    aiForm.ai_render_provider = c.ai_render_provider;
    aiForm.openai_base_url = c.openai_base_url; aiForm.openai_image_model = c.openai_image_model;
    aiForm.openai_image_size = c.openai_image_size; aiForm.openai_image_quality = c.openai_image_quality;
    aiForm.openai_image_output_format = c.openai_image_output_format;
    aiForm.openai_request_timeout_seconds = c.openai_request_timeout_seconds; aiForm.apiKeyInput = "";
    aiForm.wanxiang_endpoint = c.wanxiang_endpoint; aiForm.wanxiang_model = c.wanxiang_model;
    aiForm.wanxiang_image_size = c.wanxiang_image_size;
    aiForm.wanxiang_request_timeout_seconds = c.wanxiang_request_timeout_seconds; aiForm.wanxiangApiKeyInput = "";
  } catch {}
  aiLoading.value = false;
}
async function saveAi() {
  try { await ElMessageBox.confirm("保存 AI 供应商配置将影响后续渲染调用和成本。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  aiSaving.value = true; aiTestResult.value = null; aiGenerationTestResult.value = null;
  const body: UpdateAdminAiProviderConfigRequest = {
    ai_render_provider: aiForm.ai_render_provider,
    openai_base_url: aiForm.openai_base_url,
    openai_image_model: aiForm.openai_image_model, openai_image_output_format: aiForm.openai_image_output_format,
    openai_image_quality: aiForm.openai_image_quality, openai_image_size: aiForm.openai_image_size,
    openai_request_timeout_seconds: aiForm.openai_request_timeout_seconds,
    wanxiang_endpoint: aiForm.wanxiang_endpoint, wanxiang_model: aiForm.wanxiang_model,
    wanxiang_image_size: aiForm.wanxiang_image_size,
    wanxiang_request_timeout_seconds: aiForm.wanxiang_request_timeout_seconds,
  };
  if (aiForm.apiKeyInput) body.api_key = aiForm.apiKeyInput;
  if (aiForm.wanxiangApiKeyInput) body.wanxiang_api_key = aiForm.wanxiangApiKeyInput;
  try { await updateAdminAiProviderConfig(body); ElMessage.success("已保存"); await loadAi(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  aiSaving.value = false;
}
async function testAi() {
  aiTesting.value = true;
  try { aiTestResult.value = await testAdminAiProviderConfig(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  aiTesting.value = false;
}
async function testAiGeneration() {
  try {
    await ElMessageBox.confirm(
      "实际生成测试会调用万相生成 1 张 1K 测试图，成功时可能产生费用。确定继续吗？",
      "确认实际生成测试",
      { confirmButtonText: "确认测试", cancelButtonText: "取消", type: "warning" },
    );
  } catch { return; }
  aiGenerationTesting.value = true;
  aiGenerationTestResult.value = null;
  try {
    aiGenerationTestResult.value = await testAdminAiProviderGenerationConfig();
  } catch (e) {
    ElMessage.error(getErrorMessage(e));
  } finally {
    aiGenerationTesting.value = false;
  }
}
// 供应商是模式切换 —— 点击即保存生效，无需再点「保存配置」
async function onProviderChange(val: string | number | boolean) {
  try {
    aiConfig.value = await updateAdminAiProviderConfig({ ai_render_provider: String(val) });
    ElMessage.success(`已切换渲染供应商：${val}`);
  } catch (e) {
    ElMessage.error(getErrorMessage(e));
    await loadAi();
  }
}

// ---- Rendering ----
const renderingLoading = ref(false), renderingSaving = ref(false);
const renderingConfig = ref<AdminRenderingConfig | null>(null);
const renderingForm = reactive({
  render_job_expire_after_minutes: 30,
  render_job_expiry_check_interval_seconds: 300, render_job_queue_backend: "celery" as string,
});

async function loadRendering() {
  renderingLoading.value = true;
  try { const c = await getAdminRenderingConfig();
    renderingConfig.value = c;
    renderingForm.render_job_expire_after_minutes = c.render_job_expire_after_minutes;
    renderingForm.render_job_expiry_check_interval_seconds = c.render_job_expiry_check_interval_seconds;
    renderingForm.render_job_queue_backend = c.render_job_queue_backend;
  } catch {}
  renderingLoading.value = false;
}
async function saveRendering() {
  try { await ElMessageBox.confirm("保存渲染策略配置将影响任务调度和过期判断。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  renderingSaving.value = true;
  try { await updateAdminRenderingConfig({ render_job_expire_after_minutes: renderingForm.render_job_expire_after_minutes, render_job_expiry_check_interval_seconds: renderingForm.render_job_expiry_check_interval_seconds }); ElMessage.success("已保存"); await loadRendering(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  renderingSaving.value = false;
}

// ---- Feature Flags ----
const flagsLoading = ref(false), flagsSaving = ref(false);
const flagsConfig = ref<AdminFeatureFlagsConfig | null>(null);
const flagsForm = reactive({ consult_lead_enabled: true, render_retry_enabled: true, wechat_subscribe_message_enabled: false });

async function loadFlags() {
  flagsLoading.value = true;
  try { const c = await getAdminFeatureFlagsConfig();
    flagsConfig.value = c;
    flagsForm.consult_lead_enabled = c.consult_lead_enabled;
    flagsForm.render_retry_enabled = c.render_retry_enabled;
    flagsForm.wechat_subscribe_message_enabled = c.wechat_subscribe_message_enabled;
  } catch {}
  flagsLoading.value = false;
}
async function saveFlags() {
  try { await ElMessageBox.confirm("保存运营开关配置将影响小程序入口和用户通知。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  flagsSaving.value = true;
  try { await updateAdminFeatureFlagsConfig({ ...flagsForm }); ElMessage.success("已保存"); await loadFlags(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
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
  try { await updateAdminKujialeConfig(body); ElMessage.success("已保存"); await loadKujiale(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  kujialeSaving.value = false;
}
async function testKujiale() {
  kujialeTesting.value = true;
  try { kujialeTestResult.value = await testAdminKujialeConfig(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  kujialeTesting.value = false;
}
// 清除一个已配置的密钥(回落到未配置)
async function clearSecret(group: string, field: string, reload: () => Promise<void>) {
  try {
    await ElMessageBox.confirm("确定清除此密钥?清除后该项将变为未配置。", "清除密钥", { confirmButtonText: "确认清除", cancelButtonText: "取消", type: "warning" });
  } catch { return; }
  try {
    await resetAdminConfigFields(group, [field]);
    ElMessage.success("已清除");
    await reload();
  } catch (e) { ElMessage.error(getErrorMessage(e)); }
}

// ---- WeChat ----
const wechatLoading = ref(false), wechatSaving = ref(false);
const wechatConfig = ref<AdminWechatConfig | null>(null);
const wechatForm = reactive({ wechat_app_id: "", appSecretInput: "", wechat_subscribe_template_render_done: "" });

async function loadWechat() {
  wechatLoading.value = true;
  try { const c = await getAdminWechatConfig();
    wechatConfig.value = c;
    wechatForm.wechat_app_id = c.wechat_app_id ?? "";
    wechatForm.wechat_subscribe_template_render_done = c.wechat_subscribe_template_render_done ?? "";
    wechatForm.appSecretInput = "";
  } catch {}
  wechatLoading.value = false;
}
async function saveWechat() {
  try { await ElMessageBox.confirm("保存微信接入配置将影响小程序登录与订阅消息。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  wechatSaving.value = true;
  const body: UpdateAdminWechatConfigRequest = {
    wechat_app_id: wechatForm.wechat_app_id,
    wechat_subscribe_template_render_done: wechatForm.wechat_subscribe_template_render_done,
  };
  if (wechatForm.appSecretInput) body.wechat_app_secret = wechatForm.appSecretInput;
  try { await updateAdminWechatConfig(body); ElMessage.success("已保存"); await loadWechat(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  wechatSaving.value = false;
}

const loaders: Record<string, () => Promise<void>> = {
  quota: loadQuota, "ai-providers": loadAi, rendering: loadRendering,
  "feature-flags": loadFlags, kujiale: loadKujiale, wechat: loadWechat,
};

watch(activeNav, (key) => { void loaders[key]?.(); }, { immediate: true });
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
