<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { useIdentityStore } from "../../stores/identity";
import { getErrorMessage } from "../../api/client";
import { getTenantProfile, updateTenantProfile } from "../../api/organization";

const identity = useIdentityStore();
const loading = ref(false);
const saving = ref(false);
const errorMsg = ref("");
const successMsg = ref("");
const form = reactive({
  code: "",
  name: "",
  contactName: "",
  phone: "",
  address: "",
  description: "",
});

async function load() {
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    const profile = await getTenantProfile(tenantId);
    form.code = profile.code;
    form.name = profile.name;
    form.contactName = profile.contact_name || "";
    form.phone = profile.phone || "";
    form.address = profile.address || "";
    form.description = profile.description || "";
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "基础信息加载失败");
  } finally {
    loading.value = false;
  }
}

async function save() {
  const tenantId = identity.tenantId;
  if (!tenantId || saving.value) return;
  if (!form.name.trim()) {
    errorMsg.value = "请填写公司名称";
    return;
  }
  if (form.phone.trim() && !/^1[3-9]\d{9}$/.test(form.phone.trim())) {
    errorMsg.value = "请输入 11 位手机号";
    return;
  }
  saving.value = true;
  errorMsg.value = "";
  successMsg.value = "";
  try {
    const profile = await updateTenantProfile(tenantId, {
      name: form.name.trim(),
      contact_name: form.contactName.trim() || null,
      phone: form.phone.trim() || null,
      address: form.address.trim() || null,
      description: form.description.trim() || null,
    });
    form.name = profile.name;
    successMsg.value = "已保存。公司名称会作为组织架构中的总公司名称。";
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "保存失败");
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <div class="ops-page" v-loading="loading">
    <el-alert v-if="errorMsg" :title="errorMsg" type="error" show-icon @close="errorMsg = ''" />
    <el-alert v-if="successMsg" :title="successMsg" type="success" show-icon @close="successMsg = ''" />
    <section class="content-panel">
      <el-form label-position="top" class="profile-form" @submit.prevent="save">
        <h2>公司身份</h2>
        <div class="form-grid">
          <el-form-item label="公司名称" required>
            <el-input v-model="form.name" maxlength="128" placeholder="请输入公司名称" />
          </el-form-item>
          <el-form-item label="租户编码">
            <el-input :model-value="form.code" disabled />
          </el-form-item>
        </div>
        <h2>联系方式</h2>
        <div class="form-grid">
          <el-form-item label="联系人">
            <el-input v-model="form.contactName" maxlength="128" placeholder="请输入联系人" />
          </el-form-item>
          <el-form-item label="联系电话">
            <el-input v-model="form.phone" maxlength="11" placeholder="请输入 11 位手机号" />
          </el-form-item>
          <el-form-item label="公司地址" class="span-2">
            <el-input v-model="form.address" maxlength="255" placeholder="请输入公司地址" />
          </el-form-item>
          <el-form-item label="公司简介" class="span-2">
            <el-input v-model="form.description" type="textarea" :rows="3" maxlength="2000" placeholder="请输入补充说明" />
          </el-form-item>
        </div>
        <div class="form-actions">
          <el-button type="primary" :loading="saving" @click="save">保存</el-button>
        </div>
      </el-form>
    </section>
  </div>
</template>

<style scoped>
.profile-form { max-width: 760px; }
.profile-form h2 { margin: 4px 0 12px; font-size: 14px; }
.form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 16px; }
.span-2 { grid-column: 1 / -1; }
.form-actions { display: flex; justify-content: flex-end; }
</style>
