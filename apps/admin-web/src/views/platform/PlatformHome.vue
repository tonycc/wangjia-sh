<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessageBox } from "element-plus";
import {
  createIdentityUser,
  createManagedTenant,
  createTenantMembership,
  deleteTenantMember,
  getErrorMessage,
  listIdentityUsers,
  listManagedTenants,
  listPlatformRoles,
  listTenantRoles,
  resetIdentityUserPassword,
  setPlatformUserRoles,
  setMemberRoles,
  setTenantModule,
  updateIdentityUser,
  updateManagedTenant,
  type IdentityUserInfo,
  type RoleItem,
  type TenantManagementInfo,
  type UserMembershipInfo,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { useLocalPagination } from "../../composables/useLocalPagination";
import TenantMembersDialog from "./TenantMembersDialog.vue";

const MODULE_OPTIONS = [
  { code: "render", label: "渲染" },
  { code: "ops", label: "运营" },
  { code: "support", label: "客服工单" },
  { code: "project", label: "项目管理" },
  { code: "supplier", label: "供应商管理" },
  { code: "material", label: "物料中心" },
];
const DEFAULT_TENANT_MODULES = ["project", "supplier", "material"];

const identity = useIdentityStore();
const loading = ref(false);
const errorMsg = ref("");
const successMsg = ref("");
const tenants = ref<TenantManagementInfo[]>([]);
const users = ref<IdentityUserInfo[]>([]);
const platformRoles = ref<RoleItem[]>([]);

const tenantDialogVisible = ref(false);
const tenantForm = ref({
  code: "",
  name: "",
  description: "",
  modules_enabled: [...DEFAULT_TENANT_MODULES],
});

const userDialogVisible = ref(false);
const userForm = ref({
  email: "",
  phone: "",
  display_name: "",
  password: "",
});
const editUserDialogVisible = ref(false);
const editingUser = ref<IdentityUserInfo | null>(null);
const editUserForm = ref({ email: "", phone: "", display_name: "" });
const editUserError = ref("");
const editUserSubmitting = ref(false);
const resetDialogVisible = ref(false);
const resettingUser = ref<IdentityUserInfo | null>(null);
const resetPassword = ref("");
const resetConfirmation = ref("");
const resetFormError = ref("");
const resetSubmitting = ref(false);

const membershipDialogVisible = ref(false);
const membershipTenant = ref<TenantManagementInfo | null>(null);
const membershipUserId = ref("");
const membershipRoleIds = ref<string[]>([]);
const membershipRoles = ref<RoleItem[]>([]);
const tenantMembersDialogVisible = ref(false);
const viewingMembersTenant = ref<TenantManagementInfo | null>(null);
const canManageMemberships = computed(() => identity.hasPermission("platform:membership:manage"));

const platformRoleDialogVisible = ref(false);
const platformRoleUser = ref<IdentityUserInfo | null>(null);
const selectedPlatformRoleIds = ref<string[]>([]);

const memberRoleDialogVisible = ref(false);
const memberRoleUser = ref<IdentityUserInfo | null>(null);
const memberRoleTenantId = ref("");
const memberRoleOptions = ref<RoleItem[]>([]);
const selectedMemberRoleIds = ref<string[]>([]);
const {
  currentPage: tenantPage,
  pageSize: tenantPageSize,
  total: tenantTotal,
  pagedItems: pagedTenants,
} = useLocalPagination(tenants);
const {
  currentPage: userPage,
  pageSize: userPageSize,
  total: userTotal,
  pagedItems: pagedUsers,
} = useLocalPagination(users);

const activeTenantCount = computed(
  () => tenants.value.filter((tenant) => tenant.status === "active").length,
);
const activeUserCount = computed(
  () => users.value.filter((user) => user.status === "active").length,
);
const availableMembershipUsers = computed(() => {
  const tenantId = membershipTenant.value?.id;
  if (!tenantId) return users.value;
  return users.value.filter(
    (user) => !user.memberships.some((membership) => membership.tenant_id === tenantId),
  );
});

async function load() {
  loading.value = true;
  errorMsg.value = "";
  try {
    const [tenantResponse, userResponse, roleResponse] = await Promise.all([
      listManagedTenants(),
      listIdentityUsers(),
      listPlatformRoles(),
    ]);
    tenants.value = tenantResponse.tenants;
    users.value = userResponse.users;
    platformRoles.value = roleResponse.roles;
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "平台数据加载失败");
  } finally {
    loading.value = false;
  }
}

function openTenantDialog() {
  tenantForm.value = {
    code: "",
    name: "",
    description: "",
    modules_enabled: [...DEFAULT_TENANT_MODULES],
  };
  tenantDialogVisible.value = true;
}

async function saveTenant() {
  if (!tenantForm.value.code.trim() || !tenantForm.value.name.trim()) return;
  try {
    await createManagedTenant({
      code: tenantForm.value.code.trim(),
      name: tenantForm.value.name.trim(),
      description: tenantForm.value.description.trim() || undefined,
      modules_enabled: tenantForm.value.modules_enabled,
    });
    tenantDialogVisible.value = false;
    await load();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "租户创建失败");
  }
}

async function toggleTenantStatus(tenant: TenantManagementInfo) {
  const nextStatus = tenant.status === "active" ? "suspended" : "active";
  const action = nextStatus === "active" ? "启用" : "停用";
  try {
    await ElMessageBox.confirm(
      `确定要${action}租户「${tenant.name}」吗？`,
      `${action}租户`,
      { confirmButtonText: action, cancelButtonText: "取消", type: "warning" },
    );
    await updateManagedTenant(tenant.id, { status: nextStatus });
    await load();
  } catch (error) {
    if (error === "cancel" || error === "close") return;
    errorMsg.value = getErrorMessage(error, `${action}租户失败`);
  }
}

async function toggleModule(
  tenant: TenantManagementInfo,
  moduleCode: string,
  enabled: boolean,
) {
  errorMsg.value = "";
  successMsg.value = "";
  try {
    await setTenantModule(tenant.id, moduleCode, enabled);
    await load();
    const label = MODULE_OPTIONS.find((item) => item.code === moduleCode)?.label ?? moduleCode;
    if (enabled && moduleCode === "project" && !tenant.modules_enabled.includes("material")) {
      successMsg.value = `已为「${tenant.name}」开通「${label}」（提示：算量匹配与项目选品建议同时开通「物料中心」）`;
    } else {
      successMsg.value = `已为「${tenant.name}」${enabled ? "开通" : "关闭"}「${label}」模块`;
    }
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "模块授权更新失败");
  }
}

function openUserDialog() {
  userForm.value = { email: "", phone: "", display_name: "", password: "" };
  userDialogVisible.value = true;
}

async function saveUser() {
  const email = userForm.value.email.trim();
  const phone = userForm.value.phone.trim();
  if (!email && !phone) {
    errorMsg.value = "邮箱和手机号至少填写一项";
    return;
  }
  if (email && !/^\S+@\S+\.\S+$/.test(email)) {
    errorMsg.value = "请输入有效的邮箱地址";
    return;
  }
  if (phone && !/^1[3-9]\d{9}$/.test(phone)) {
    errorMsg.value = "请输入有效的 11 位手机号";
    return;
  }
  if (userForm.value.password.length < 8) {
    errorMsg.value = "初始密码至少需要 8 个字符";
    return;
  }
  try {
    await createIdentityUser({
      email: email || null,
      phone: phone || null,
      display_name: userForm.value.display_name.trim() || undefined,
      password: userForm.value.password,
    });
    userDialogVisible.value = false;
    await load();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "用户创建失败");
  }
}

async function toggleUserStatus(user: IdentityUserInfo) {
  const nextStatus = user.status === "active" ? "disabled" : "active";
  const action = nextStatus === "active" ? "启用" : "禁用";
  try {
    await ElMessageBox.confirm(
      `确定要${action}用户「${user.display_name || user.email || user.phone}」吗？`,
      `${action}用户`,
      { confirmButtonText: action, cancelButtonText: "取消", type: "warning" },
    );
    await updateIdentityUser(user.id, { status: nextStatus });
    await load();
  } catch (error) {
    if (error === "cancel" || error === "close") return;
    errorMsg.value = getErrorMessage(error, `${action}用户失败`);
  }
}

function openEditUser(user: IdentityUserInfo) {
  editingUser.value = user;
  editUserForm.value = {
    email: user.email || "",
    phone: user.phone || "",
    display_name: user.display_name || "",
  };
  editUserError.value = "";
  editUserDialogVisible.value = true;
}

async function saveEditedUser() {
  const user = editingUser.value;
  if (!user || editUserSubmitting.value) return;
  const email = editUserForm.value.email.trim();
  const phone = editUserForm.value.phone.trim();
  if (!email && !phone) {
    editUserError.value = "邮箱和手机号至少填写一项";
    return;
  }
  if (email && !/^\S+@\S+\.\S+$/.test(email)) {
    editUserError.value = "请输入有效的邮箱地址";
    return;
  }
  if (phone && !/^1[3-9]\d{9}$/.test(phone)) {
    editUserError.value = "请输入有效的 11 位手机号";
    return;
  }
  editUserSubmitting.value = true;
  editUserError.value = "";
  try {
    await updateIdentityUser(user.id, {
      email: email || null,
      phone: phone || null,
      display_name: editUserForm.value.display_name.trim() || null,
    });
    editUserDialogVisible.value = false;
    successMsg.value = `用户「${editUserForm.value.display_name.trim() || email || phone}」的信息已更新`;
    await load();
  } catch (error) {
    const message = getErrorMessage(error, "用户资料更新失败");
    editUserError.value = message.includes("IDENTITY_USER_EXISTS")
      ? "邮箱或手机号已被其他账号使用。" : message;
  } finally {
    editUserSubmitting.value = false;
  }
}

function openPasswordReset(user: IdentityUserInfo) {
  resettingUser.value = user;
  resetPassword.value = "";
  resetConfirmation.value = "";
  resetFormError.value = "";
  resetDialogVisible.value = true;
}

function clearPasswordReset() {
  resetPassword.value = "";
  resetConfirmation.value = "";
  resettingUser.value = null;
}

async function submitPasswordReset() {
  const user = resettingUser.value;
  if (!user || resetSubmitting.value) return;
  if (resetPassword.value.length < 8) {
    resetFormError.value = "新密码至少需要 8 个字符";
    return;
  }
  if (resetPassword.value !== resetConfirmation.value) {
    resetFormError.value = "两次输入的密码不一致";
    return;
  }
  resetSubmitting.value = true;
  resetFormError.value = "";
  try {
    await resetIdentityUserPassword(user.id, resetPassword.value);
    resetDialogVisible.value = false;
    successMsg.value = `用户「${user.display_name || user.email || user.phone}」的密码已重置，现有会话已退出`;
    clearPasswordReset();
  } catch (error) {
    resetFormError.value = getErrorMessage(error, "密码重置失败");
  } finally {
    resetSubmitting.value = false;
  }
}

function openPlatformRoleDialog(user: IdentityUserInfo) {
  platformRoleUser.value = user;
  selectedPlatformRoleIds.value = platformRoles.value
    .filter((role) => user.platform_roles.includes(role.code))
    .map((role) => role.id);
  platformRoleDialogVisible.value = true;
}

async function savePlatformRoles() {
  if (!platformRoleUser.value) return;
  try {
    await setPlatformUserRoles(platformRoleUser.value.id, selectedPlatformRoleIds.value);
    platformRoleDialogVisible.value = false;
    await load();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "平台角色更新失败");
  }
}

async function loadExistingMembershipRoles(tenantId: string) {
  const user = memberRoleUser.value;
  if (!user || !tenantId) return;
  const membership = user.memberships.find((item) => item.tenant_id === tenantId);
  if (!membership) return;
  try {
    const response = await listTenantRoles(tenantId);
    memberRoleOptions.value = response.roles;
    selectedMemberRoleIds.value = response.roles
      .filter((role) => membership.roles.includes(role.code))
      .map((role) => role.id);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "租户角色加载失败");
  }
}

async function openMemberRoleDialog(user: IdentityUserInfo) {
  if (user.memberships.length === 0) return;
  memberRoleUser.value = user;
  memberRoleTenantId.value = user.memberships[0].tenant_id;
  await loadExistingMembershipRoles(memberRoleTenantId.value);
  memberRoleDialogVisible.value = true;
}

async function saveExistingMemberRoles() {
  const user = memberRoleUser.value;
  if (!user || !memberRoleTenantId.value) return;
  try {
    await setMemberRoles(
      memberRoleTenantId.value,
      user.id,
      selectedMemberRoleIds.value,
    );
    memberRoleDialogVisible.value = false;
    await load();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "租户角色更新失败");
  }
}

async function openMembershipDialog(tenant: TenantManagementInfo) {
  membershipTenant.value = tenant;
  membershipUserId.value = "";
  membershipRoleIds.value = [];
  try {
    const response = await listTenantRoles(tenant.id);
    membershipRoles.value = response.roles;
    membershipDialogVisible.value = true;
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "租户角色加载失败");
  }
}

async function saveMembership() {
  if (!membershipTenant.value || !membershipUserId.value) return;
  try {
    await createTenantMembership(
      membershipTenant.value.id,
      membershipUserId.value,
      membershipRoleIds.value,
    );
    membershipDialogVisible.value = false;
    await load();
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "成员添加失败");
  }
}

function openTenantMembersDialog(tenant: TenantManagementInfo) {
  viewingMembersTenant.value = tenant;
  tenantMembersDialogVisible.value = true;
}

async function onTenantMembersChanged(message: string) {
  successMsg.value = message;
  await load();
}

async function removeUserFromTenant(user: IdentityUserInfo, membership: UserMembershipInfo) {
  if (!canManageMemberships.value) return;
  const label = user.display_name || user.email || user.phone || user.id;
  try {
    await ElMessageBox.confirm(
      `确定将「${label}」移出租户「${membership.tenant_name}」吗？该用户在该租户的会话将立即退出，账号本身仍保留。`,
      "移出租户成员",
      { confirmButtonText: "移出", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  errorMsg.value = "";
  successMsg.value = "";
  try {
    await deleteTenantMember(membership.tenant_id, user.id);
    await load();
    successMsg.value = `已将「${label}」移出租户「${membership.tenant_name}」`;
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "移出租户成员失败");
  }
}

onMounted(load);
</script>

<template>
  <div class="platform-home" v-loading="loading">
      <div class="page-heading">
        <div>
          <h2 class="page-title">平台管理后台</h2>
          <p class="page-subtitle">管理租户、统一身份、平台角色和成员归属</p>
        </div>
        <el-button @click="load">刷新</el-button>
      </div>

      <el-alert
        v-if="errorMsg"
        :title="errorMsg"
        type="error"
        show-icon
        class="section-note"
        @close="errorMsg = ''"
      />
      <el-alert
        v-if="successMsg"
        :title="successMsg"
        type="success"
        show-icon
        class="section-note"
        @close="successMsg = ''"
      />

      <div class="metric-grid">
        <div class="metric-card">
          <div class="metric-label">活跃租户</div>
          <div class="metric-value">{{ activeTenantCount }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">活跃 IAM 用户</div>
          <div class="metric-value">{{ activeUserCount }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">当前平台权限点</div>
          <div class="metric-value">{{ identity.permissions.length }}</div>
        </div>
      </div>

      <section class="platform-section">
        <div class="section-heading">
          <h3 class="section-title">租户与模块授权</h3>
          <el-button type="primary" @click="openTenantDialog">新建租户</el-button>
        </div>
        <el-table :data="pagedTenants" border empty-text="暂无租户">
          <el-table-column prop="name" label="租户" min-width="170">
            <template #default="{ row }">
              <div class="primary-text">{{ row.name }}</div>
              <div class="secondary-text">{{ row.code }}</div>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small">
                {{ row.status === "active" ? "活跃" : "已停用" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="模块授权" min-width="340">
            <template #default="{ row }">
              <div class="module-checkbox-group">
                <el-checkbox
                  v-for="module in MODULE_OPTIONS"
                  :key="module.code"
                  :model-value="row.modules_enabled.includes(module.code)"
                  @change="toggleModule(row, module.code, Boolean($event))"
                >
                  {{ module.label }}
                </el-checkbox>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="250" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="canManageMemberships"
                size="small"
                text
                data-action="platform-tenant-members"
                @click="openTenantMembersDialog(row)"
              >成员</el-button>
              <el-button size="small" text @click="openMembershipDialog(row)">添加成员</el-button>
              <el-button
                size="small"
                text
                :type="row.status === 'active' ? 'danger' : 'primary'"
                @click="toggleTenantStatus(row)"
              >
                {{ row.status === "active" ? "停用" : "启用" }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="tenantTotal > 0" class="local-pagination">
          <el-pagination
            v-model:current-page="tenantPage"
            v-model:page-size="tenantPageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="tenantTotal"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>
      </section>

      <section class="platform-section">
        <div class="section-heading">
          <h3 class="section-title">统一身份与平台角色</h3>
          <el-button type="primary" @click="openUserDialog">新建用户</el-button>
        </div>
        <el-table :data="pagedUsers" border empty-text="暂无用户">
          <el-table-column label="姓名" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <div class="primary-text">{{ row.display_name || "—" }}</div>
            </template>
          </el-table-column>
          <el-table-column label="登录账号" min-width="300" show-overflow-tooltip>
            <template #default="{ row }">
              {{ [row.email, row.phone].filter(Boolean).join(" / ") || "—" }}
            </template>
          </el-table-column>
          <el-table-column label="状态" width="85">
            <template #default="{ row }">
              <el-tag :type="row.status === 'active' ? 'success' : 'info'" size="small">
                {{ row.status === "active" ? "活跃" : "已禁用" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="平台角色" min-width="150">
            <template #default="{ row }">
              <el-tag v-for="role in row.platform_roles" :key="role" size="small">
                {{ role }}
              </el-tag>
              <span v-if="row.platform_roles.length === 0" class="secondary-text">无</span>
            </template>
          </el-table-column>
          <el-table-column label="租户归属" min-width="220">
            <template #default="{ row }">
              <el-tag
                v-for="membership in row.memberships"
                :key="membership.membership_id"
                size="small"
                type="info"
                class="membership-tag"
                :closable="canManageMemberships"
                data-action="platform-user-membership-tag"
                @close="removeUserFromTenant(row, membership)"
              >
                {{ membership.tenant_name }} · {{ membership.roles.join("/") || "零权限" }}
              </el-tag>
              <span v-if="row.memberships.length === 0" class="secondary-text">未加入租户</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="420" fixed="right">
            <template #default="{ row }">
              <el-button size="small" text data-action="platform-edit-user" @click="openEditUser(row)">编辑资料</el-button>
              <el-button size="small" text @click="openPlatformRoleDialog(row)">平台角色</el-button>
              <el-button
                v-if="row.memberships.length > 0"
                size="small"
                text
                @click="openMemberRoleDialog(row)"
              >
                租户角色
              </el-button>
              <el-button
                size="small"
                text
                data-action="platform-reset-user-password"
                @click="openPasswordReset(row)"
              >重置密码</el-button>
              <el-button
                size="small"
                text
                :type="row.status === 'active' ? 'danger' : 'primary'"
                @click="toggleUserStatus(row)"
              >
                {{ row.status === "active" ? "禁用" : "启用" }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="userTotal > 0" class="local-pagination">
          <el-pagination
            v-model:current-page="userPage"
            v-model:page-size="userPageSize"
            :page-sizes="[10, 20, 50, 100]"
            :total="userTotal"
            background
            layout="total, sizes, prev, pager, next"
            size="small"
          />
        </div>
      </section>
    <el-dialog v-model="tenantDialogVisible" title="新建租户" width="520px">
      <el-form label-position="top">
        <el-form-item label="租户 Code">
          <el-input v-model="tenantForm.code" placeholder="如：shanghai-design" />
        </el-form-item>
        <el-form-item label="租户名称">
          <el-input v-model="tenantForm.name" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="tenantForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="初始模块">
          <el-checkbox-group v-model="tenantForm.modules_enabled">
            <el-checkbox v-for="module in MODULE_OPTIONS" :key="module.code" :value="module.code">
              {{ module.label }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="tenantDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveTenant">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="userDialogVisible" title="新建 IAM 用户" width="520px">
      <el-form label-position="top">
        <el-form-item label="邮箱（与手机号至少填写一项）"><el-input v-model="userForm.email" /></el-form-item>
        <el-form-item label="手机号（与邮箱至少填写一项）"><el-input v-model="userForm.phone" maxlength="11" /></el-form-item>
        <el-form-item label="显示名称（选填）"><el-input v-model="userForm.display_name" /></el-form-item>
        <el-form-item label="初始密码（至少 8 位）">
          <el-input v-model="userForm.password" type="password" show-password />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="userDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveUser">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editUserDialogVisible" title="编辑用户资料" width="520px">
      <el-alert v-if="editUserError" :title="editUserError" type="error" :closable="false" show-icon class="form-error" />
      <el-form label-position="top" @submit.prevent="saveEditedUser">
        <el-form-item label="显示名称">
          <el-input v-model="editUserForm.display_name" data-action="platform-edit-display-name" maxlength="128" />
        </el-form-item>
        <el-form-item label="邮箱（与手机号至少填写一项）">
          <el-input v-model="editUserForm.email" data-action="platform-edit-email" maxlength="255" />
        </el-form-item>
        <el-form-item label="手机号（与邮箱至少填写一项）">
          <el-input v-model="editUserForm.phone" data-action="platform-edit-phone" maxlength="11" />
        </el-form-item>
      </el-form>
      <p class="dialog-hint">修改邮箱或手机号会改变该用户在所有租户的登录账号。</p>
      <template #footer>
        <el-button :disabled="editUserSubmitting" @click="editUserDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="editUserSubmitting" data-action="submit-platform-edit-user" @click="saveEditedUser">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="membershipDialogVisible" title="添加租户成员" width="520px">
      <p class="dialog-hint">目标租户：{{ membershipTenant?.name }}</p>
      <el-form label-position="top">
        <el-form-item label="用户">
          <el-select v-model="membershipUserId" filterable style="width: 100%">
            <el-option
              v-for="user in availableMembershipUsers"
              :key="user.id"
              :label="user.display_name || user.email || user.phone || user.id"
              :value="user.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="初始角色（可留空，成员将保持零权限）">
          <el-checkbox-group v-model="membershipRoleIds" class="role-options">
            <el-checkbox v-for="role in membershipRoles" :key="role.id" :value="role.id">
              {{ role.name }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="membershipDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveMembership">添加</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="platformRoleDialogVisible" title="编辑平台角色" width="480px">
      <p class="dialog-hint">
        用户：{{ platformRoleUser?.display_name || platformRoleUser?.email }}
      </p>
      <el-checkbox-group v-model="selectedPlatformRoleIds" class="role-options">
        <el-checkbox v-for="role in platformRoles" :key="role.id" :value="role.id">
          {{ role.name }}（{{ role.code }}）
        </el-checkbox>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="platformRoleDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="savePlatformRoles">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="memberRoleDialogVisible" title="编辑租户角色" width="520px">
      <p class="dialog-hint">
        用户：{{ memberRoleUser?.display_name || memberRoleUser?.email }}
      </p>
      <el-form label-position="top">
        <el-form-item label="租户">
          <el-select
            v-model="memberRoleTenantId"
            style="width: 100%"
            @change="loadExistingMembershipRoles"
          >
            <el-option
              v-for="membership in memberRoleUser?.memberships || []"
              :key="membership.membership_id"
              :label="membership.tenant_name"
              :value="membership.tenant_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="角色（整体覆盖，可清空为零权限）">
          <el-checkbox-group v-model="selectedMemberRoleIds" class="role-options">
            <el-checkbox v-for="role in memberRoleOptions" :key="role.id" :value="role.id">
              {{ role.name }}
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="memberRoleDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveExistingMemberRoles">保存</el-button>
      </template>
    </el-dialog>
    <el-dialog
      v-model="resetDialogVisible"
      title="重置用户密码"
      width="500px"
      @closed="clearPasswordReset"
    >
      <el-alert
        v-if="resetFormError"
        :title="resetFormError"
        type="error"
        :closable="false"
        show-icon
        class="form-error"
      />
      <p v-if="resettingUser" class="dialog-hint">
        为 <strong>{{ resettingUser.display_name || resettingUser.email || resettingUser.phone }}</strong>
        设置新密码。成功后该账号在所有租户及平台的会话将退出；请通过安全渠道告知用户新密码。
      </p>
      <el-form label-position="top" @submit.prevent="submitPasswordReset">
        <el-form-item label="新密码" required>
          <el-input
            v-model="resetPassword"
            data-action="platform-reset-password-input"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="至少 8 个字符"
            maxlength="255"
          />
        </el-form-item>
        <el-form-item label="确认新密码" required>
          <el-input
            v-model="resetConfirmation"
            data-action="platform-reset-password-confirmation"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="再次输入新密码"
            maxlength="255"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="resetSubmitting" @click="resetDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="resetSubmitting"
          data-action="submit-platform-password-reset"
          @click="submitPasswordReset"
        >确认重置</el-button>
      </template>
    </el-dialog>
    <TenantMembersDialog
      v-model="tenantMembersDialogVisible"
      :tenant="viewingMembersTenant"
      :can-manage-memberships="canManageMemberships"
      @changed="onTenantMembersChanged"
    />
  </div>
</template>

<style scoped>
.section-heading,
.page-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.section-title,
.primary-text {
  font-weight: 700;
  color: #1f2a22;
}
.secondary-text,
.dialog-hint {
  font-size: 12px;
  color: #718075;
}
.page-heading {
  margin-bottom: 20px;
}
.page-title {
  margin: 0 0 4px;
  font-size: 22px;
  color: #1f2a22;
}
.page-subtitle,
.dialog-hint {
  margin: 0;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
  margin-bottom: 20px;
}
.metric-card,
.platform-section {
  background: #fff;
  border: 1px solid #dfe7dd;
  border-radius: 10px;
}
.metric-card {
  padding: 16px 18px;
}
.metric-label {
  font-size: 12px;
  color: #7c887e;
  margin-bottom: 6px;
}
.metric-value {
  font-size: 22px;
  font-weight: 700;
  color: #315c3b;
}
.platform-section {
  padding: 18px;
  margin-bottom: 20px;
}
.section-heading {
  margin-bottom: 14px;
}
.section-title {
  margin: 0;
  font-size: 16px;
}
.section-note {
  margin-bottom: 16px;
}
.membership-tag {
  margin: 2px 4px 2px 0;
}
.local-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}
.role-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.module-checkbox-group {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
}
@media (max-width: 900px) {
  .metric-grid {
    grid-template-columns: 1fr;
  }
}
</style>
