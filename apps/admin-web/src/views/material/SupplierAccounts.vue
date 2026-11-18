<script setup lang="ts">
import { onMounted, ref } from "vue";
import { getErrorMessage } from "../../api/client";
import {
  addOwnSupplierAccount,
  getOwnSupplier,
  resetOwnSupplierPassword,
  setOwnSupplierAccountStatus,
  type OwnSupplier,
} from "../../api/brandParty";

const loading = ref(false);
const accountSubmitting = ref(false);
const error = ref("");
const notice = ref("");
const accountError = ref("");
const accountDialog = ref(false);
const party = ref<OwnSupplier | null>(null);
const accountForm = ref({ displayName: "", account: "", password: "" });

async function load() {
  loading.value = true;
  error.value = "";
  try {
    party.value = await getOwnSupplier();
  } catch (err) {
    party.value = null;
    error.value = getErrorMessage(err, "加载内部账号失败");
  } finally {
    loading.value = false;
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
    const created = await addOwnSupplierAccount({
      display_name: accountForm.value.displayName.trim(),
      account: accountForm.value.account.trim(),
      password: accountForm.value.password.trim() || null,
    });
    accountDialog.value = false;
    notice.value = `员工账号已添加。账号 ${created.account}，初始密码 ${created.initial_password}`;
    await load();
  } catch (err) {
    accountError.value = getErrorMessage(err, "添加员工失败");
  } finally {
    accountSubmitting.value = false;
  }
}

async function toggleAccount(accountId: string, status: string) {
  error.value = "";
  try {
    await setOwnSupplierAccountStatus(accountId, status === "active" ? "disabled" : "active");
    await load();
  } catch (err) {
    error.value = getErrorMessage(err, "更新账号失败");
  }
}

async function resetPassword(accountId: string) {
  error.value = "";
  try {
    const result = await resetOwnSupplierPassword(accountId);
    notice.value = `密码已重置。新密码 ${result.initial_password}`;
  } catch (err) {
    error.value = getErrorMessage(err, "重置密码失败");
  }
}

onMounted(() => {
  void load();
});
</script>

<template>
  <div v-loading="loading" class="ops-page">
    <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />
    <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

    <section v-if="party" class="content-panel">
      <div class="panel-toolbar">
        <p class="muted">你是「{{ party.name }}」的管理员。每家供应商只有这一个管理员可以添加和管理员工。</p>
        <el-button type="primary" data-action="add-staff" @click="openAccount">添加员工</el-button>
      </div>
      <el-table :data="party.accounts" class="data-table" empty-text="暂无登录账号" style="width: 100%">
        <el-table-column label="姓名" min-width="140">
          <template #default="{ row }">
            {{ row.display_name }}
            <el-tag v-if="row.is_admin" size="small" disable-transitions>管理员</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="登录账号" min-width="220" prop="account" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small" disable-transitions>
              {{ row.status === "active" ? "启用" : "停用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <template v-if="!row.is_self">
              <el-button link type="primary" size="small" @click="resetPassword(row.id)">重置密码</el-button>
              <el-button
                link
                :type="row.status === 'active' ? 'danger' : 'primary'"
                size="small"
                @click="toggleAccount(row.id, row.status)"
              >
                {{ row.status === "active" ? "停用" : "启用" }}
              </el-button>
            </template>
            <span v-else class="muted">当前账号</span>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="accountDialog" title="添加员工" width="480px">
      <el-alert v-if="accountError" :title="accountError" type="error" :closable="false" show-icon class="form-error" />
      <el-form label-position="top" @submit.prevent="submitAccount">
        <el-form-item label="登录人姓名" required>
          <el-input v-model="accountForm.displayName" maxlength="128" placeholder="在系统中显示的姓名" />
        </el-form-item>
        <el-form-item label="登录账号" required>
          <el-input v-model="accountForm.account" maxlength="255" placeholder="手机号或邮箱" data-field="login-account" />
          <div class="field-hint">手机号为 11 位，邮箱不区分大小写。</div>
        </el-form-item>
        <el-form-item label="初始密码（选填）">
          <el-input
            v-model="accountForm.password"
            type="password"
            show-password
            maxlength="128"
            autocomplete="new-password"
            placeholder="留空则自动生成"
          />
          <div class="field-hint">自行填写时至少 6 位。添加成功后只显示一次。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="accountDialog = false">取消</el-button>
        <el-button type="primary" :loading="accountSubmitting" data-action="submit-staff" @click="submitAccount">
          添加
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.field-hint {
  margin-top: 4px;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.form-error {
  margin-bottom: 12px;
}
</style>
