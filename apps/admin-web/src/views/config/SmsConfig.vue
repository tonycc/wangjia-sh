<template>
  <div v-loading="loading" class="content-panel sms-panel">
    <div class="panel-heading">
      <div>
        <div class="panel-title">短信配置</div>
        <div class="status-note">腾讯云短信通道、人机验证与 C 端登录开关。</div>
      </div>
      <div class="key-tags">
        <el-tag effect="plain" :type="config?.tencent_secret_id_configured ? 'success' : 'warning'">
          SecretId：{{ config?.tencent_secret_id_configured ? "已配置" : "未配置" }}
        </el-tag>
        <el-tag effect="plain" :type="config?.tencent_secret_key_configured ? 'success' : 'warning'">
          SecretKey：{{ config?.tencent_secret_key_configured ? "已配置" : "未配置" }}
        </el-tag>
        <el-tag effect="plain" :type="config?.captcha_app_secret_key_configured ? 'success' : 'warning'">
          人机密钥：{{ config?.captcha_app_secret_key_configured ? "已配置" : "未配置" }}
        </el-tag>
      </div>
    </div>

    <el-form label-position="top" class="sms-form">
      <div class="form-grid">
        <el-form-item>
          <template #label>
            启用 Web 短信登录
            <SrcTag :fields="config?.customized_fields" name="plan_web_enabled" />
          </template>
          <el-switch v-model="form.plan_web_enabled" :disabled="!canWrite" />
        </el-form-item>
        <el-form-item>
          <template #label>
            全站每日短信上限
            <SrcTag :fields="config?.customized_fields" name="plan_web_sms_daily_limit" />
          </template>
          <el-input-number
            v-model="form.plan_web_sms_daily_limit"
            :min="1"
            :max="1000000"
            :disabled="!canWrite"
            controls-position="right"
          />
        </el-form-item>
      </div>

      <el-divider content-position="left">腾讯云短信</el-divider>

      <div class="form-grid">
        <el-form-item>
          <template #label>
            腾讯云地域
            <SrcTag :fields="config?.customized_fields" name="plan_web_sms_region" />
          </template>
          <el-select
            v-model="form.plan_web_sms_region"
            filterable
            allow-create
            default-first-option
            :disabled="!canWrite"
            placeholder="请选择或输入地域"
          >
            <el-option v-for="region in regionOptions" :key="region.value" :label="region.label" :value="region.value" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <template #label>
            短信 SDK AppId
            <SrcTag :fields="config?.customized_fields" name="plan_web_sms_sdk_app_id" />
          </template>
          <el-input v-model.trim="form.plan_web_sms_sdk_app_id" :disabled="!canWrite" placeholder="如 1400xxxxxx" />
        </el-form-item>
      </div>

      <div class="form-grid">
        <el-form-item>
          <template #label>
            短信签名
            <SrcTag :fields="config?.customized_fields" name="plan_web_sms_sign_name" />
          </template>
          <el-input v-model.trim="form.plan_web_sms_sign_name" :disabled="!canWrite" placeholder="已审核通过的签名名称" />
        </el-form-item>
        <el-form-item>
          <template #label>
            短信模板 ID
            <SrcTag :fields="config?.customized_fields" name="plan_web_sms_template_id" />
          </template>
          <el-input v-model.trim="form.plan_web_sms_template_id" :disabled="!canWrite" placeholder="已审核通过的模板 ID" />
        </el-form-item>
      </div>

      <div class="form-grid">
        <el-form-item>
          <template #label>
            SecretId
            <SrcTag :fields="config?.customized_fields" name="plan_web_tencent_secret_id" />
          </template>
          <el-input
            v-model.trim="form.secretIdInput"
            type="password"
            show-password
            autocomplete="new-password"
            :disabled="!canWrite"
            :placeholder="secretPlaceholder(config?.tencent_secret_id_configured, config?.tencent_secret_id_masked)"
          >
            <template v-if="canWrite && config?.tencent_secret_id_configured" #append>
              <el-button @click="clearSecret('plan_web_tencent_secret_id')">清除</el-button>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item>
          <template #label>
            SecretKey
            <SrcTag :fields="config?.customized_fields" name="plan_web_tencent_secret_key" />
          </template>
          <el-input
            v-model.trim="form.secretKeyInput"
            type="password"
            show-password
            autocomplete="new-password"
            :disabled="!canWrite"
            :placeholder="secretPlaceholder(config?.tencent_secret_key_configured, config?.tencent_secret_key_masked)"
          >
            <template v-if="canWrite && config?.tencent_secret_key_configured" #append>
              <el-button @click="clearSecret('plan_web_tencent_secret_key')">清除</el-button>
            </template>
          </el-input>
        </el-form-item>
      </div>

      <el-divider content-position="left">人机验证</el-divider>

      <div class="form-grid">
        <el-form-item>
          <template #label>
            Captcha AppId
            <SrcTag :fields="config?.customized_fields" name="plan_web_captcha_app_id" />
          </template>
          <el-input v-model.trim="form.captchaAppIdInput" :disabled="!canWrite" placeholder="数字 AppId" />
        </el-form-item>
        <el-form-item>
          <template #label>
            Captcha AppSecretKey
            <SrcTag :fields="config?.customized_fields" name="plan_web_captcha_app_secret_key" />
          </template>
          <el-input
            v-model.trim="form.captchaSecretInput"
            type="password"
            show-password
            autocomplete="new-password"
            :disabled="!canWrite"
            :placeholder="secretPlaceholder(config?.captcha_app_secret_key_configured, config?.captcha_app_secret_key_masked)"
          >
            <template v-if="canWrite && config?.captcha_app_secret_key_configured" #append>
              <el-button @click="clearSecret('plan_web_captcha_app_secret_key')">清除</el-button>
            </template>
          </el-input>
        </el-form-item>
      </div>

      <el-form-item v-if="canWrite">
        <div class="form-actions">
          <el-button @click="load">重置</el-button>
          <el-button type="primary" :loading="saving" @click="save">保存配置</el-button>
        </div>
      </el-form-item>
    </el-form>
  </div>
</template>

<script setup lang="ts">
import { computed, h, onMounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox, ElTag } from "element-plus";

import {
  getAdminSmsConfig,
  getErrorMessage,
  resetAdminConfigFields,
  updateAdminSmsConfig,
  type AdminSmsConfig,
  type UpdateAdminSmsConfigRequest,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";

const SrcTag = (props: { fields?: string[]; name: string }) => {
  const custom = props.fields?.includes(props.name) ?? false;
  return h(
    ElTag,
    { size: "small", type: custom ? "warning" : "info", effect: "plain" },
    () => (custom ? "已自定义" : "默认"),
  );
};

const regionOptions = [
  { label: "广州 (ap-guangzhou)", value: "ap-guangzhou" },
  { label: "南京 (ap-nanjing)", value: "ap-nanjing" },
  { label: "北京 (ap-beijing)", value: "ap-beijing" },
  { label: "上海 (ap-shanghai)", value: "ap-shanghai" },
];

const identity = useIdentityStore();
const canWrite = computed(() => identity.hasPermission("admin:config:write"));

const loading = ref(false);
const saving = ref(false);
const config = ref<AdminSmsConfig | null>(null);
const form = reactive({
  plan_web_enabled: false,
  plan_web_sms_daily_limit: 2000,
  plan_web_sms_region: "ap-guangzhou",
  plan_web_sms_sdk_app_id: "",
  plan_web_sms_sign_name: "",
  plan_web_sms_template_id: "",
  captchaAppIdInput: "",
  secretIdInput: "",
  secretKeyInput: "",
  captchaSecretInput: "",
});

function secretPlaceholder(configured?: boolean, masked?: string) {
  if (masked) return `当前 ${masked}，留空则保持不变`;
  if (configured) return "已配置，留空则保持不变";
  return "未配置，请输入";
}

async function load() {
  loading.value = true;
  try {
    const c = await getAdminSmsConfig();
    config.value = c;
    form.plan_web_enabled = c.plan_web_enabled;
    form.plan_web_sms_daily_limit = c.plan_web_sms_daily_limit;
    form.plan_web_sms_region = c.plan_web_sms_region || "ap-guangzhou";
    form.plan_web_sms_sdk_app_id = c.plan_web_sms_sdk_app_id ?? "";
    form.plan_web_sms_sign_name = c.plan_web_sms_sign_name ?? "";
    form.plan_web_sms_template_id = c.plan_web_sms_template_id ?? "";
    form.captchaAppIdInput = c.plan_web_captcha_app_id ? String(c.plan_web_captcha_app_id) : "";
    form.secretIdInput = "";
    form.secretKeyInput = "";
    form.captchaSecretInput = "";
  } catch (e) {
    ElMessage.error(getErrorMessage(e));
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (form.captchaAppIdInput && !/^\d+$/.test(form.captchaAppIdInput)) {
    ElMessage.warning("Captcha AppId 须为纯数字");
    return;
  }
  try {
    await ElMessageBox.confirm(
      "保存短信配置将立即影响 Web 端短信验证码发送与人机验证。",
      "二次确认",
      { confirmButtonText: "确认保存", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  saving.value = true;
  const body: UpdateAdminSmsConfigRequest = {
    plan_web_enabled: form.plan_web_enabled,
    plan_web_sms_daily_limit: form.plan_web_sms_daily_limit,
    plan_web_sms_region: form.plan_web_sms_region,
    plan_web_sms_sdk_app_id: form.plan_web_sms_sdk_app_id,
    plan_web_sms_sign_name: form.plan_web_sms_sign_name,
    plan_web_sms_template_id: form.plan_web_sms_template_id,
    plan_web_captcha_app_id: form.captchaAppIdInput ? Number(form.captchaAppIdInput) : 0,
  };
  if (form.secretIdInput) body.plan_web_tencent_secret_id = form.secretIdInput;
  if (form.secretKeyInput) body.plan_web_tencent_secret_key = form.secretKeyInput;
  if (form.captchaSecretInput) body.plan_web_captcha_app_secret_key = form.captchaSecretInput;
  try {
    await updateAdminSmsConfig(body);
    ElMessage.success("已保存");
    await load();
  } catch (e) {
    ElMessage.error(getErrorMessage(e));
  } finally {
    saving.value = false;
  }
}

async function clearSecret(field: string) {
  try {
    await ElMessageBox.confirm(
      "确定清除此密钥？清除后该项将回落到默认或未配置状态。",
      "清除密钥",
      { confirmButtonText: "确认清除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await resetAdminConfigFields("sms", [field]);
    ElMessage.success("已清除");
    await load();
  } catch (e) {
    ElMessage.error(getErrorMessage(e));
  }
}

onMounted(() => {
  void load();
});

defineExpose({ load });
</script>

<style scoped>
.sms-panel { max-width: 800px; }
.sms-form { max-width: 640px; }
.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 18px;
}
.form-actions { display: flex; gap: 10px; }
.key-tags { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
