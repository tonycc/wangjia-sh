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
              <div class="status-note">当前租户的每日免费渲染额度。</div>
            </div>
            <el-tag effect="plain" type="info">{{ currentTenantTag }}</el-tag>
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

        <AiModelConfig v-if="activeNav === 'ai-models'" />

        <SemanticCategoryConfig v-if="activeNav === 'semantic-categories'" ref="categoryRef" />

        <!-- Rendering -->
        <div v-if="activeNav === 'rendering'" v-loading="renderingLoading" class="content-panel config-panel">
          <div class="panel-heading">
            <div>
              <div class="panel-title">渲染与质检</div>
              <div class="status-note">任务调度和质量门禁配置。</div>
            </div>
            <el-tag effect="plain" type="info">{{ currentTenantTag }}</el-tag>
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
            <el-divider content-position="left">质量门禁</el-divider>
            <el-form-item label="恢复交付模式">
              <div class="mode-summary">
                <el-tag
                  :type="renderingForm.render_recovery_mode === 'execute' ? 'danger' : 'info'"
                  effect="plain"
                >
                  {{ recoveryModeLabel }}
                </el-tag>
                <span class="status-note">
                  {{ renderingForm.render_recovery_mode === "execute"
                    ? "候选完成同步质检后再决定是否交付。"
                    : "效果图先交付，质检报告仅用于观测，不会撤回结果。" }}
                </span>
              </div>
            </el-form-item>
            <div class="form-grid quality-grid">
              <el-form-item label="Q0 输入一致性">
                <el-tag type="info" effect="plain">固定开启</el-tag>
              </el-form-item>
              <el-form-item label="Q1 文件完整性">
                <el-tag type="info" effect="plain">固定开启</el-tag>
              </el-form-item>
            </div>
            <el-form-item>
              <template #label>Q2 图像伪影 <SrcTag :fields="renderingConfig?.customized_fields" name="render_quality_q2_mode" /></template>
              <el-segmented v-model="renderingForm.render_quality_q2_mode" :options="qualityModeOptions" />
            </el-form-item>
            <el-form-item>
              <template #label>Q3 语义结构 <SrcTag :fields="renderingConfig?.customized_fields" name="render_quality_q3_mode" /></template>
              <el-segmented v-model="renderingForm.render_quality_q3_mode" :options="qualityModeOptions" />
            </el-form-item>
            <el-divider content-position="left">风格参考图</el-divider>
            <el-form-item>
              <template #label>缺少适配风格图时 <SrcTag :fields="renderingConfig?.customized_fields" name="render_style_reference_mode" /></template>
              <el-segmented
                v-model="renderingForm.render_style_reference_mode"
                :options="styleReferenceModeOptions"
              />
              <div class="field-note">
                双图降级会继续使用白模和语义图；严格要求会在建单冻结阶段拒绝缺少已审核参考图的空间。
              </div>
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

        <SmsConfig v-if="activeNav === 'sms'" />
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, h, nextTick, reactive, ref, watch } from "vue";
import { ElMessage, ElMessageBox, ElTag } from "element-plus";

import {
  getAdminFeatureFlagsConfig, getAdminKujialeConfig,
  getAdminQuotaConfig, getAdminRenderingConfig, getAdminWechatConfig, getErrorMessage,
  testAdminKujialeConfig, updateAdminFeatureFlagsConfig,
  updateAdminKujialeConfig, updateAdminQuotaConfig, updateAdminRenderingConfig,
  updateAdminWechatConfig, resetAdminConfigFields,
  type AdminFeatureFlagsConfig, type AdminKujialeConfig,
  type AdminQuotaConfig, type AdminRenderingConfig, type AdminWechatConfig,
  type QualityGateMode,
  type ProviderConnectionTestResult,
  type UpdateAdminKujialeConfigRequest,
  type UpdateAdminWechatConfigRequest,
} from "../../api/client";
import AiModelConfig from "./AiModelConfig.vue";
import SemanticCategoryConfig from "./SemanticCategoryConfig.vue";
import SmsConfig from "./SmsConfig.vue";
import { useIdentityStore } from "../../stores/identity";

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

const identity = useIdentityStore();
const currentTenantTag = computed(
  () => identity.tenant?.code || identity.tenant?.name || "system_default",
);
// 语义类别页签首屏调用 design_asset:read 接口：无读取权限的角色隐藏该页签，避免稳定 403
const canReadDesignAssets = computed(() => identity.hasPermission("design_asset:read"));

const navItems = computed(() => {
  const items = [
    { key: "quota", label: "用量配额" },
    { key: "ai-models", label: "AI 模型" },
    ...(canReadDesignAssets.value
      ? [{ key: "semantic-categories", label: "语义类别" }]
      : []),
    { key: "rendering", label: "渲染参数" },
    { key: "feature-flags", label: "运营开关" },
    { key: "kujiale", label: "酷家乐接入" },
    { key: "wechat", label: "微信接入" },
    { key: "sms", label: "短信配置" },
  ];
  return items;
});

const categoryRef = ref<InstanceType<typeof SemanticCategoryConfig> | null>(null);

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

// ---- Rendering ----
const renderingLoading = ref(false), renderingSaving = ref(false);
const renderingConfig = ref<AdminRenderingConfig | null>(null);
const qualityModeOptions = [
  { label: "关闭", value: "off" },
  { label: "仅记录", value: "shadow" },
  { label: "门禁", value: "enforce" },
] satisfies Array<{ label: string; value: QualityGateMode }>;
const styleReferenceModeOptions = [
  { label: "双图降级", value: "dual_fallback" },
  { label: "严格要求", value: "required" },
] satisfies Array<{ label: string; value: "dual_fallback" | "required" }>;
const renderingForm = reactive({
  render_job_expire_after_minutes: 30,
  render_job_expiry_check_interval_seconds: 300, render_job_queue_backend: "celery" as string,
  render_quality_q2_mode: "shadow" as QualityGateMode,
  render_quality_q3_mode: "shadow" as QualityGateMode,
  render_style_reference_mode: "dual_fallback" as "dual_fallback" | "required",
  render_recovery_mode: "off" as "off" | "plan_only" | "execute",
});
const recoveryModeLabel = computed(() => ({
  off: "关闭恢复",
  plan_only: "仅规划",
  execute: "同步执行",
}[renderingForm.render_recovery_mode]));

async function loadRendering() {
  renderingLoading.value = true;
  try { const c = await getAdminRenderingConfig();
    renderingConfig.value = c;
    renderingForm.render_job_expire_after_minutes = c.render_job_expire_after_minutes;
    renderingForm.render_job_expiry_check_interval_seconds = c.render_job_expiry_check_interval_seconds;
    renderingForm.render_job_queue_backend = c.render_job_queue_backend;
    renderingForm.render_quality_q2_mode = c.render_quality_q2_mode;
    renderingForm.render_quality_q3_mode = c.render_quality_q3_mode;
    renderingForm.render_style_reference_mode = c.render_style_reference_mode;
    renderingForm.render_recovery_mode = c.render_recovery_mode;
  } catch {}
  renderingLoading.value = false;
}
async function saveRendering() {
  const deliveryEffect = renderingForm.render_recovery_mode === "execute"
    ? "门禁模式会参与候选拦截和自动恢复。"
    : "当前恢复模式不会阻断或撤回已交付效果图。";
  try { await ElMessageBox.confirm(`保存后仅影响新建任务；${deliveryEffect}`, "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  renderingSaving.value = true;
  try { await updateAdminRenderingConfig({
    render_job_expire_after_minutes: renderingForm.render_job_expire_after_minutes,
    render_job_expiry_check_interval_seconds: renderingForm.render_job_expiry_check_interval_seconds,
    render_quality_q2_mode: renderingForm.render_quality_q2_mode,
    render_quality_q3_mode: renderingForm.render_quality_q3_mode,
    render_style_reference_mode: renderingForm.render_style_reference_mode,
  }); ElMessage.success("已保存"); await loadRendering(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  renderingSaving.value = false;
}

// ---- Feature Flags ----
const flagsLoading = ref(false), flagsSaving = ref(false);
const flagsConfig = ref<AdminFeatureFlagsConfig | null>(null);
const flagsForm = reactive({
  consult_lead_enabled: true,
  render_retry_enabled: true,
  wechat_subscribe_message_enabled: false,
});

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
  quota: loadQuota, rendering: loadRendering,
  "feature-flags": loadFlags, kujiale: loadKujiale, wechat: loadWechat,
  "semantic-categories": async () => {
    await nextTick();
    await categoryRef.value?.load();
  },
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
.quality-grid { margin-bottom: 2px; }
.mode-summary { display: flex; align-items: center; gap: 10px; min-height: 32px; }

.key-tags { display: flex; gap: 8px; }

.test-result { margin-top: 14px; }
</style>
