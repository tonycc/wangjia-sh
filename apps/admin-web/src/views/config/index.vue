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
          <el-alert
            title="双轨影子评测默认关闭；启用前请确认 PBR 基础图能力已由运维开启。该开关只产生影子 candidate 和审计证据，不会切换用户可见结果或 selected 资产。"
            type="warning"
            :closable="false"
            class="config-risk-alert"
          />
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
              <template #label>控制图风格 <SrcTag :fields="renderingConfig?.customized_fields" name="render_control_map_style" /></template>
              <el-select v-model="renderingForm.render_control_map_style" style="width: 240px">
                <el-option label="lineart（线框，默认）" value="lineart" />
                <el-option label="semantic（语义平涂）" value="semantic" />
                <el-option label="solid（L4 定稿·家具硬约束前提）" value="solid" />
              </el-select>
              <div class="status-note">L4 硬约束路线用 solid。注意：下方“家具进控制图”仅在此项为 solid 时才生效。</div>
            </el-form-item>
            <el-form-item>
              <template #label>精修模型 <SrcTag :fields="renderingConfig?.customized_fields" name="render_refiner_model_name" /></template>
              <el-input v-model.trim="renderingForm.render_refiner_model_name" placeholder="填精修模型的配置名称启用双模型串联；留空=单模型" clearable />
              <div class="status-note">双模型串联(OPT4-5)：主模型出结构准底图 → 该模型 img2img 精修补家具美学。填一个已配置模型的名称(如 wan2.7)。</div>
            </el-form-item>
            <el-form-item>
              <template #label>家具进控制图 <SrcTag :fields="renderingConfig?.customized_fields" name="render_furniture_control_style" /></template>
              <el-select v-model="renderingForm.render_furniture_control_style" style="width: 240px">
                <el-option label="none（关闭）" value="none" />
                <el-option label="footprint（地面框）" value="footprint" />
                <el-option label="wireframe（3D 线框·产线配方）" value="wireframe" />
                <el-option label="filled（实心块）" value="filled" />
              </el-select>
              <div class="status-note">LI-4 硬约束：把求解布局(含用户拖拽覆盖)的家具体块叠加进 solid 控制图，配合双模型让家具摆位忠实到出图。仅 solid 控制图生效；wireframe 为 spike 定稿配方。</div>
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
              <template #label>正式渲染链路 <SrcTag :fields="renderingConfig?.customized_fields" name="render_pipeline" /></template>
              <el-segmented
                v-model="renderingForm.render_pipeline"
                :options="[
                  { label: 'AI 主链（默认）', value: 'ai' },
                  { label: 'PBR 基础图', value: 'pbr' },
                ]"
              />
              <div class="status-note">只影响之后新建的渲染任务；已有任务按创建时冻结的链路继续执行。PBR 选项需要部署环境已启用 PBR 能力。</div>
            </el-form-item>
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
              <template #label>SceneCompiler preview 影子 <SrcTag :fields="flagsConfig?.customized_fields" name="scene_compiler_preview_shadow_enabled" /></template>
              <el-switch v-model="flagsForm.scene_compiler_preview_shadow_enabled" />
            </el-form-item>
            <el-form-item>
              <template #label>新旧链双轨影子评测 <SrcTag :fields="flagsConfig?.customized_fields" name="shadow_dual_pipeline_enabled" /></template>
              <el-switch v-model="flagsForm.shadow_dual_pipeline_enabled" />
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
  getAdminFeatureFlagsConfig, getAdminKujialeConfig,
  getAdminQuotaConfig, getAdminRenderingConfig, getAdminWechatConfig, getErrorMessage,
  testAdminKujialeConfig, updateAdminFeatureFlagsConfig,
  updateAdminKujialeConfig, updateAdminQuotaConfig, updateAdminRenderingConfig,
  updateAdminWechatConfig, resetAdminConfigFields,
  type AdminFeatureFlagsConfig, type AdminKujialeConfig,
  type AdminQuotaConfig, type AdminRenderingConfig, type AdminWechatConfig,
  type ProviderConnectionTestResult,
  type UpdateAdminKujialeConfigRequest,
  type UpdateAdminWechatConfigRequest,
} from "../../api/client";
import AiModelConfig from "./AiModelConfig.vue";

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
  { key: "ai-models", label: "AI 模型" },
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

// ---- Rendering ----
const renderingLoading = ref(false), renderingSaving = ref(false);
const renderingConfig = ref<AdminRenderingConfig | null>(null);
const renderingForm = reactive({
  render_job_expire_after_minutes: 30,
  render_job_expiry_check_interval_seconds: 300, render_job_queue_backend: "celery" as string,
  render_pipeline: "ai" as "ai" | "pbr",
  render_control_map_style: "lineart" as string,
  render_refiner_model_name: "",
  render_furniture_control_style: "none" as string,
});

async function loadRendering() {
  renderingLoading.value = true;
  try { const c = await getAdminRenderingConfig();
    renderingConfig.value = c;
    renderingForm.render_job_expire_after_minutes = c.render_job_expire_after_minutes;
    renderingForm.render_job_expiry_check_interval_seconds = c.render_job_expiry_check_interval_seconds;
    renderingForm.render_job_queue_backend = c.render_job_queue_backend;
    renderingForm.render_pipeline = c.render_pipeline;
    renderingForm.render_control_map_style = c.render_control_map_style;
    renderingForm.render_refiner_model_name = c.render_refiner_model_name;
    renderingForm.render_furniture_control_style = c.render_furniture_control_style;
  } catch {}
  renderingLoading.value = false;
}
async function saveRendering() {
  try { await ElMessageBox.confirm("保存渲染策略配置将影响任务调度和过期判断。", "二次确认", { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" }); } catch { return; }
  renderingSaving.value = true;
  try { await updateAdminRenderingConfig({ render_pipeline: renderingForm.render_pipeline, render_job_expire_after_minutes: renderingForm.render_job_expire_after_minutes, render_job_expiry_check_interval_seconds: renderingForm.render_job_expiry_check_interval_seconds, render_control_map_style: renderingForm.render_control_map_style, render_refiner_model_name: renderingForm.render_refiner_model_name.trim(), render_furniture_control_style: renderingForm.render_furniture_control_style }); ElMessage.success("已保存"); await loadRendering(); } catch (e) { ElMessage.error(getErrorMessage(e)); }
  renderingSaving.value = false;
}

// ---- Feature Flags ----
const flagsLoading = ref(false), flagsSaving = ref(false);
const flagsConfig = ref<AdminFeatureFlagsConfig | null>(null);
const flagsForm = reactive({
  consult_lead_enabled: true,
  render_retry_enabled: true,
  wechat_subscribe_message_enabled: false,
  scene_compiler_preview_shadow_enabled: false,
  shadow_dual_pipeline_enabled: false,
});

async function loadFlags() {
  flagsLoading.value = true;
  try { const c = await getAdminFeatureFlagsConfig();
    flagsConfig.value = c;
    flagsForm.consult_lead_enabled = c.consult_lead_enabled;
    flagsForm.render_retry_enabled = c.render_retry_enabled;
    flagsForm.wechat_subscribe_message_enabled = c.wechat_subscribe_message_enabled;
    flagsForm.scene_compiler_preview_shadow_enabled = c.scene_compiler_preview_shadow_enabled;
    flagsForm.shadow_dual_pipeline_enabled = c.shadow_dual_pipeline_enabled;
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
