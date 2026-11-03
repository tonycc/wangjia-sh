<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { getErrorMessage } from "../../api/client";
import {
  addBrandPartyAccount,
  getBrandParty,
  resetBrandPartyPassword,
  setBrandPartyAccountStatus,
  setBrandPartyStatus,
  updateBrandParty,
  type BrandPartyDetail,
} from "../../api/brandParty";

const route = useRoute();
const loading = ref(false);
const error = ref("");
const notice = ref("");
const party = ref<BrandPartyDetail | null>(null);
const editing = ref(false);
const saving = ref(false);
const form = ref({ name: "", region: "", contactName: "", contactPhone: "", description: "" });

const accountDialog = ref(false);
const accountSubmitting = ref(false);
const accountError = ref("");
const accountForm = ref({ displayName: "", account: "", password: "" });

const partyId = () => String(route.params.id || "");

async function load() {
  loading.value = true;
  error.value = "";
  try {
    party.value = await getBrandParty(partyId());
    form.value = {
      name: party.value.name,
      region: party.value.region || "",
      contactName: party.value.contact_name || "",
      contactPhone: party.value.contact_phone || "",
      description: party.value.description || "",
    };
  } catch (err) {
    error.value = getErrorMessage(err, "加载品牌方失败");
  } finally {
    loading.value = false;
  }
}

async function saveProfile() {
  saving.value = true;
  error.value = "";
  try {
    party.value = await updateBrandParty(partyId(), {
      name: form.value.name.trim(),
      region: form.value.region.trim() || null,
      contact_name: form.value.contactName.trim(),
      contact_phone: form.value.contactPhone.trim(),
      description: form.value.description.trim() || null,
    });
    editing.value = false;
  } catch (err) {
    error.value = getErrorMessage(err, "保存失败");
  } finally {
    saving.value = false;
  }
}

async function toggleParty() {
  if (!party.value) return;
  error.value = "";
  try {
    party.value = await setBrandPartyStatus(
      party.value.id,
      party.value.status === "active" ? "disabled" : "active",
    );
  } catch (err) {
    error.value = getErrorMessage(err, "更新状态失败");
  }
}

function openAccount() {
  accountForm.value = { displayName: "", account: "", password: "" };
  accountError.value = "";
  accountDialog.value = true;
}

async function submitAccount() {
  accountError.value = "";
  if (!accountForm.value.displayName.trim() || !accountForm.value.account.trim()) {
    accountError.value = "请填写登录人姓名和登录账号";
    return;
  }
  accountSubmitting.value = true;
  try {
    const created = await addBrandPartyAccount(partyId(), {
      display_name: accountForm.value.displayName.trim(),
      account: accountForm.value.account.trim(),
      password: accountForm.value.password.trim() || null,
    });
    accountDialog.value = false;
    notice.value = `登录账号已添加。账号 ${created.account}，初始密码 ${created.initial_password}`;
    await load();
  } catch (err) {
    accountError.value = getErrorMessage(err, "添加账号失败");
  } finally {
    accountSubmitting.value = false;
  }
}

async function toggleAccount(accountId: string, status: string) {
  error.value = "";
  try {
    await setBrandPartyAccountStatus(partyId(), accountId, status === "active" ? "disabled" : "active");
    await load();
  } catch (err) {
    error.value = getErrorMessage(err, "更新账号失败");
  }
}

async function resetPassword(accountId: string) {
  error.value = "";
  try {
    const result = await resetBrandPartyPassword(partyId(), accountId);
    notice.value = `密码已重置。新密码 ${result.initial_password}`;
  } catch (err) {
    error.value = getErrorMessage(err, "重置密码失败");
  }
}

onMounted(load);
</script>

<template>
  <div v-loading="loading" class="ops-page">
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />
    <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

    <section v-if="party" class="content-panel">
      <div class="detail-head">
        <div>
          <h2>{{ party.name }}</h2>
          <p>{{ party.region || "未填写地区" }}<template v-if="party.description"> · {{ party.description }}</template></p>
        </div>
        <div>
          <el-button @click="editing = !editing">{{ editing ? "取消编辑" : "编辑资料" }}</el-button>
          <el-button :type="party.status === 'active' ? 'danger' : 'primary'" plain @click="toggleParty">
            {{ party.status === "active" ? "停用" : "启用" }}
          </el-button>
        </div>
      </div>
      <el-form v-if="editing" label-position="top" class="profile-form">
        <el-form-item label="品牌方名称"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="所在地区"><el-input v-model="form.region" /></el-form-item>
        <el-form-item label="联系人"><el-input v-model="form.contactName" /></el-form-item>
        <el-form-item label="联系电话"><el-input v-model="form.contactPhone" maxlength="11" /></el-form-item>
        <el-form-item label="说明"><el-input v-model="form.description" type="textarea" /></el-form-item>
        <el-button type="primary" :loading="saving" @click="saveProfile">保存</el-button>
      </el-form>
      <p v-else>联系人 {{ party.contact_name || "—" }} · {{ party.contact_phone || "—" }}</p>
    </section>

    <section v-if="party" class="content-panel">
      <div class="detail-head">
        <h3>登录账号</h3>
        <el-button type="primary" data-action="add-account" @click="openAccount">添加账号</el-button>
      </div>
      <p class="hint">停用品牌方后，其登录账号无法登录。已有品牌和产品会保留。</p>
      <el-table :data="party.accounts" class="data-table" empty-text="暂无登录账号">
        <el-table-column label="姓名" min-width="120" prop="display_name" />
        <el-table-column label="登录账号" min-width="200" prop="account" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
              {{ row.status === "active" ? "启用" : "停用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="resetPassword(row.id)">重置密码</el-button>
            <el-button link :type="row.status === 'active' ? 'danger' : 'primary'" size="small" @click="toggleAccount(row.id, row.status)">
              {{ row.status === "active" ? "停用" : "启用" }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="accountDialog" title="添加登录账号" width="480px">
      <el-alert v-if="accountError" :title="accountError" type="error" :closable="false" show-icon />
      <el-form label-position="top">
        <el-form-item label="登录人姓名" required>
          <el-input v-model="accountForm.displayName" />
        </el-form-item>
        <el-form-item label="登录账号" required>
          <el-input v-model="accountForm.account" placeholder="手机号或邮箱" data-field="login-account" />
        </el-form-item>
        <el-form-item label="初始密码">
          <el-input v-model="accountForm.password" placeholder="留空则自动生成" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="accountDialog = false">取消</el-button>
        <el-button type="primary" :loading="accountSubmitting" @click="submitAccount">添加</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.detail-head {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
}
.detail-head h2,
.detail-head h3,
.detail-head p {
  margin: 0;
}
.hint {
  color: var(--el-text-color-secondary);
}
.profile-form {
  max-width: 640px;
}
</style>
