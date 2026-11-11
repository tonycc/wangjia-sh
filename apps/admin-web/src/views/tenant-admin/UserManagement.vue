<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import {
  createTenantUser,
  deleteTenantMember,
  inviteExistingUser,
  getErrorMessage,
  listTenantMembers,
  listTenantRoles,
  resetTenantMemberPassword,
  updateTenantMember,
  type MemberInfo,
  type RoleItem,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";
import {
  companyOptions,
  companyPayload,
  listOrganizations,
  type OrganizationTree,
} from "../../api/organization";

type StatusFilter = "all" | "active" | "disabled";
type SortMode = "joined" | "lastLogin";

const identity = useIdentityStore();
const members = ref<MemberInfo[]>([]);
const allRoles = ref<RoleItem[]>([]);
const orgTree = ref<OrganizationTree | null>(null);
const loading = ref(false);
const errorMsg = ref("");
const successMsg = ref("");

const keyword = ref("");
const appliedKeyword = ref("");
const statusFilter = ref<StatusFilter>("all");
const roleFilter = ref("");
const sortMode = ref<SortMode>("joined");

const createDialogVisible = ref(false);
const createMode = ref<"new" | "existing">("new");
const createSubmitting = ref(false);
const createFormError = ref("");
const createForm = reactive({
  email: "",
  phone: "",
  account: "",
  displayName: "",
  password: "",
  roleIds: [] as string[],
  companyId: "",
});

const roleDialogVisible = ref(false);
const roleSubmitting = ref(false);
const roleFormError = ref("");
const editingMember = ref<MemberInfo | null>(null);
const selectedRoleIds = ref<string[]>([]);
const editCompanyId = ref("");
const editForm = reactive({ email: "", phone: "", displayName: "" });
const resetDialogVisible = ref(false);
const resetSubmitting = ref(false);
const resetFormError = ref("");
const resettingMember = ref<MemberInfo | null>(null);
const resetForm = reactive({ password: "", confirmation: "" });

const canInvite = computed(() => identity.hasPermission("tenant:invite"));
const canManageRoles = computed(() => identity.hasAnyPermission(
  "tenant:user:manage",
  "tenant:member:manage",
));
const memberStatus = (member: MemberInfo) =>
  member.identity_status === "disabled" ? "disabled" : member.status;

const statusTabs = computed(() => [
  { key: "all" as const, label: "全部", count: members.value.length },
  {
    key: "active" as const,
    label: "正常",
    count: members.value.filter((member) => memberStatus(member) === "active").length,
  },
  {
    key: "disabled" as const,
    label: "非正常",
    count: members.value.filter((member) => memberStatus(member) !== "active").length,
  },
]);

const filteredMembers = computed(() => {
  const query = appliedKeyword.value.toLocaleLowerCase();
  const filtered = members.value.filter((member) => {
    const matchesStatus = statusFilter.value === "all"
      || (statusFilter.value === "active" && memberStatus(member) === "active")
      || (statusFilter.value === "disabled" && memberStatus(member) !== "active");
    const matchesRole = !roleFilter.value || member.roles.includes(roleFilter.value);
    const matchesKeyword = !query || [member.display_name, member.email, member.phone]
      .some((value) => value?.toLocaleLowerCase().includes(query));
    return matchesStatus && matchesRole && matchesKeyword;
  });
  const timestamp = (value: string | null) => value ? Date.parse(value) || 0 : 0;
  return filtered.sort((left, right) => {
    const leftTime = sortMode.value === "joined"
      ? timestamp(left.joined_at) : timestamp(left.last_login_at);
    const rightTime = sortMode.value === "joined"
      ? timestamp(right.joined_at) : timestamp(right.last_login_at);
    return rightTime - leftTime || right.joined_at.localeCompare(left.joined_at)
      || left.identity_user_id.localeCompare(right.identity_user_id);
  });
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedMembers,
} = useLocalPagination(filteredMembers, [appliedKeyword, statusFilter, roleFilter, sortMode]);

async function load() {
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  loading.value = true;
  errorMsg.value = "";
  try {
    const [rolesResponse, membersResponse] = await Promise.all([
      listTenantRoles(tenantId),
      listTenantMembers(tenantId),
    ]);
    allRoles.value = rolesResponse.roles;
    members.value = membersResponse.members;
    try {
      orgTree.value = await listOrganizations(tenantId);
    } catch {
      orgTree.value = null;
    }
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "用户列表加载失败");
  } finally {
    loading.value = false;
  }
}

function applyFilters() {
  appliedKeyword.value = keyword.value.trim();
}

function resetFilters() {
  keyword.value = "";
  appliedKeyword.value = "";
  statusFilter.value = "all";
  roleFilter.value = "";
  sortMode.value = "joined";
}

function formatDateTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
}

function statusLabel(status: string | null | undefined): string {
  if (status === "active") return "正常";
  if (status === "disabled") return "已停用";
  return status || "—";
}

const roleNames = computed(() => new Map(allRoles.value.map((role) => [role.code, role.name])));
function roleName(code: string): string {
  return roleNames.value.get(code) || code;
}

const roleNamesForMember = (member: MemberInfo) =>
  member.roles.length ? member.roles.map(roleName).join("、") : "未分配角色";

function resetCreateForm() {
  createForm.email = "";
  createForm.phone = "";
  createForm.account = "";
  createForm.displayName = "";
  createForm.password = "";
  createForm.roleIds = [];
  createForm.companyId = "";
  createFormError.value = "";
}

function roleNeedsCompany(roleIds: string[]): boolean {
  return allRoles.value.some((role) => roleIds.includes(role.id) && role.code === "project-ops");
}

const createNeedsCompany = computed(() => roleNeedsCompany(createForm.roleIds));
const editNeedsCompany = computed(() => roleNeedsCompany(selectedRoleIds.value));
const selectableCompanies = computed(() => orgTree.value ? companyOptions(orgTree.value) : []);

function openCreate() {
  resetCreateForm();
  createMode.value = "new";
  createDialogVisible.value = true;
}

async function submitCreate() {
  const tenantId = identity.tenantId;
  if (!tenantId || createSubmitting.value) return;
  const mode = createMode.value;
  const email = createForm.email.trim();
  const phone = createForm.phone.trim();
  const account = createForm.account.trim();
  if (mode === "existing" && !/^\S+@\S+\.\S+$/.test(account) && !/^1[3-9]\d{9}$/.test(account)) {
    createFormError.value = "请输入有效的邮箱或手机号";
    return;
  }
  if (mode === "new" && !email && !phone) {
    createFormError.value = "邮箱和手机号至少填写一项";
    return;
  }
  if (mode === "new" && email && !/^\S+@\S+\.\S+$/.test(email)) {
    createFormError.value = "请输入有效的邮箱地址";
    return;
  }
  if (mode === "new" && phone && !/^1[3-9]\d{9}$/.test(phone)) {
    createFormError.value = "请输入有效的 11 位手机号";
    return;
  }
  if (mode === "new" && createForm.password.length < 8) {
    createFormError.value = "初始密码至少需要 8 个字符";
    return;
  }
  if (createNeedsCompany.value && !createForm.companyId) {
    createFormError.value = "项目运营必须选择所属公司";
    return;
  }
  const company = createNeedsCompany.value ? companyPayload(createForm.companyId) : {};
  createSubmitting.value = true;
  createFormError.value = "";
  try {
    const member = mode === "existing"
      ? await inviteExistingUser(tenantId, { account, role_ids: createForm.roleIds, ...company })
      : await createTenantUser(tenantId, {
        email: email || null,
        phone: phone || null,
        display_name: createForm.displayName.trim() || null,
        password: createForm.password,
        role_ids: createForm.roleIds,
        ...company,
      });
    createDialogVisible.value = false;
    successMsg.value = `用户「${member.display_name || member.email || member.phone}」${mode === "existing" ? "邀请" : "创建"}成功`;
    await load();
  } catch (error) {
    const message = getErrorMessage(error);
    createFormError.value = message.includes("IDENTITY_USER_EXISTS")
      ? "邮箱或手机号已被使用；若该用户已有账号，请切换到“邀请已有账号”。"
      : message.includes("MEMBERSHIP_EXISTS")
        ? "该用户已经是当前租户成员。"
        : message.includes("IDENTITY_USER_INACTIVE")
          ? "该账号已停用，请联系平台管理员。"
          : message === "接口请求失败（404）" && mode === "existing"
            ? "未找到该账号，请切换到“新建账号”。"
            : message;
  } finally {
    createSubmitting.value = false;
  }
}

function openRoleBinding(member: MemberInfo) {
  editingMember.value = member;
  editForm.email = member.email || "";
  editForm.phone = member.phone || "";
  editForm.displayName = member.display_name || "";
  selectedRoleIds.value = allRoles.value
    .filter((role) => member.roles.includes(role.code))
    .map((role) => role.id);
  editCompanyId.value = member.headquarters ? "headquarters" : member.organization_id || "";
  roleFormError.value = "";
  roleDialogVisible.value = true;
}

async function saveRoles() {
  const tenantId = identity.tenantId;
  const member = editingMember.value;
  if (!tenantId || !member || roleSubmitting.value) return;
  const email = editForm.email.trim();
  const phone = editForm.phone.trim();
  if (!email && !phone) {
    roleFormError.value = "邮箱和手机号至少填写一项";
    return;
  }
  if (email && !/^\S+@\S+\.\S+$/.test(email)) {
    roleFormError.value = "请输入有效的邮箱地址";
    return;
  }
  if (phone && !/^1[3-9]\d{9}$/.test(phone)) {
    roleFormError.value = "请输入有效的 11 位手机号";
    return;
  }
  if (editNeedsCompany.value && !editCompanyId.value) {
    roleFormError.value = "项目运营必须选择所属公司";
    return;
  }
  const company = editNeedsCompany.value ? companyPayload(editCompanyId.value) : {};
  roleSubmitting.value = true;
  roleFormError.value = "";
  try {
    await updateTenantMember(tenantId, member.identity_user_id, {
      email: email || null,
      phone: phone || null,
      display_name: editForm.displayName.trim() || null,
      role_ids: selectedRoleIds.value,
      ...company,
    });
    roleDialogVisible.value = false;
    successMsg.value = `用户「${editForm.displayName.trim() || email || phone}」的信息已更新`;
    await load();
  } catch (error) {
    const message = getErrorMessage(error);
    roleFormError.value = message.includes("LAST_TENANT_ADMIN_REQUIRED")
      ? "不能移除最后一个企业管理员，每个企业至少需要一名企业管理员。"
      : message.includes("IDENTITY_USER_EXISTS")
        ? "邮箱或手机号已被其他账号使用。"
        : message;
  } finally {
    roleSubmitting.value = false;
  }
}

function openPasswordReset(member: MemberInfo) {
  resettingMember.value = member;
  resetForm.password = "";
  resetForm.confirmation = "";
  resetFormError.value = "";
  resetDialogVisible.value = true;
}

function clearPasswordReset() {
  resetForm.password = "";
  resetForm.confirmation = "";
  resettingMember.value = null;
}

async function submitPasswordReset() {
  const tenantId = identity.tenantId;
  const member = resettingMember.value;
  if (!tenantId || !member || resetSubmitting.value) return;
  if (resetForm.password.length < 8) {
    resetFormError.value = "新密码至少需要 8 个字符";
    return;
  }
  if (resetForm.password !== resetForm.confirmation) {
    resetFormError.value = "两次输入的密码不一致";
    return;
  }
  resetSubmitting.value = true;
  resetFormError.value = "";
  try {
    await resetTenantMemberPassword(tenantId, member.identity_user_id, resetForm.password);
    resetDialogVisible.value = false;
    successMsg.value = `用户「${member.display_name || member.email || member.phone}」的密码已重置，现有会话已退出`;
    clearPasswordReset();
  } catch (error) {
    resetFormError.value = getErrorMessage(error, "密码重置失败");
  } finally {
    resetSubmitting.value = false;
  }
}

function memberLabel(member: MemberInfo) {
  return member.display_name || member.email || member.phone || "该用户";
}

function formatDeleteError(error: unknown) {
  const message = getErrorMessage(error, "删除用户失败");
  if (message.includes("LAST_TENANT_ADMIN_REQUIRED")) return "至少保留一名企业管理员。";
  if (message.includes("CANNOT_DELETE_SELF") || message.includes("不能删除当前登录账号")) {
    return "不能删除当前登录账号。";
  }
  return message;
}

async function deleteMember(member: MemberInfo) {
  const tenantId = identity.tenantId;
  if (!tenantId || member.identity_user_id === identity.identityUserId) return;
  try {
    await ElMessageBox.confirm(
      `确定将「${memberLabel(member)}」移出当前租户吗？该用户会立即退出登录。账号仍可被重新邀请。`,
      "删除用户",
      { confirmButtonText: "删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await deleteTenantMember(tenantId, member.identity_user_id);
    await load();
    successMsg.value = `已将「${memberLabel(member)}」移出当前租户`;
  } catch (error) {
    errorMsg.value = formatDeleteError(error);
  }
}

onMounted(load);
</script>

<template>
  <div class="ops-page">
    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      @close="errorMsg = ''"
    />
    <el-alert
      v-if="successMsg"
      :title="successMsg"
      type="success"
      show-icon
      @close="successMsg = ''"
    />

    <section class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in statusTabs"
          :key="tab.key"
          class="status-tab"
          :class="{ active: statusFilter === tab.key }"
          type="button"
          @click="statusFilter = tab.key"
        >
          {{ tab.label }}
          <span class="tab-count">{{ tab.count }}</span>
        </button>
      </div>
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索姓名、邮箱或手机号"
          style="width: 280px"
          @keyup.enter="applyFilters"
          @clear="applyFilters"
        />
        <el-select
          v-model="roleFilter"
          clearable
          placeholder="全部角色"
          style="width: 180px"
        >
          <el-option
            v-for="role in allRoles"
            :key="role.id"
            :label="role.name"
            :value="role.code"
          />
        </el-select>
        <el-select v-model="sortMode" aria-label="排序方式" style="width: 150px">
          <el-option label="最近加入" value="joined" />
          <el-option label="最近登录" value="lastLogin" />
        </el-select>
        <el-button type="primary" @click="applyFilters">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
        <el-button
          v-if="canInvite"
          type="primary"
          class="create-button"
          data-action="create-user"
          @click="openCreate"
        >
          新增用户
        </el-button>
      </div>
    </section>

    <section class="content-panel">
      <div class="panel-toolbar">
        <span class="muted">当前显示 {{ filteredMembers.length }} / {{ members.length }} 位用户</span>
        <el-button text :loading="loading" @click="load">刷新</el-button>
      </div>
      <el-table
        :data="pagedMembers"
        v-loading="loading"
        class="data-table"
        :empty-text="members.length === 0 ? '暂无用户' : '没有符合筛选条件的用户'"
        style="width: 100%"
      >
        <el-table-column label="姓名" width="150" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.display_name || "—" }}
          </template>
        </el-table-column>
        <el-table-column label="登录账号" min-width="300" show-overflow-tooltip>
          <template #default="{ row }">
            {{ [row.email, row.phone].filter(Boolean).join(" / ") || "—" }}
          </template>
        </el-table-column>
        <el-table-column label="账号状态" width="115">
          <template #default="{ row }">
            <el-tag
              :type="row.identity_status === 'active' ? 'success' : 'info'"
              size="small"
              disable-transitions
            >
              {{ statusLabel(row.identity_status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="成员状态" width="115">
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'active' ? 'success' : 'info'"
              size="small"
              disable-transitions
            >
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="角色" min-width="240" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="role-summary" :title="roleNamesForMember(row)">{{ roleNamesForMember(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="所属公司" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ row.organization_name || "—" }}</template>
        </el-table-column>
        <el-table-column label="MFA" width="100">
          <template #default="{ row }">
            <el-tag
              :type="row.mfa_enabled ? 'success' : 'info'"
              size="small"
              disable-transitions
            >
              {{ row.mfa_enabled ? "已开启" : "未开启" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近登录" width="170">
          <template #default="{ row }">{{ row.last_login_at ? formatDateTime(row.last_login_at) : "从未登录" }}</template>
        </el-table-column>
        <el-table-column label="加入时间" width="170">
          <template #default="{ row }">{{ formatDateTime(row.joined_at) }}</template>
        </el-table-column>
        <el-table-column v-if="canManageRoles" label="操作" width="240" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              data-action="edit-user"
              @click="openRoleBinding(row)"
            >
              编辑
            </el-button>
            <el-button
              link
              type="primary"
              size="small"
              data-action="reset-user-password"
              @click="openPasswordReset(row)"
            >
              重置密码
            </el-button>
            <el-button
              v-if="row.identity_user_id !== identity.identityUserId"
              link
              type="danger"
              size="small"
              data-action="delete-user"
              @click="deleteMember(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 位用户</span>
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          background
          layout="total, sizes, prev, pager, next"
          size="small"
        />
      </div>
    </section>

    <el-dialog v-model="createDialogVisible" title="新增用户" width="720px">
      <el-alert
        v-if="createFormError"
        :title="createFormError"
        type="error"
        :closable="false"
        show-icon
        class="form-error"
      />
      <el-form label-position="top" @submit.prevent="submitCreate">
        <el-form-item label="账号类型">
          <el-radio-group v-model="createMode" :disabled="createSubmitting" @change="createFormError = ''">
            <el-radio value="new">新建账号</el-radio>
            <el-radio value="existing">邀请已有账号</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="createMode === 'existing'" label="登录账号" required>
          <el-input v-model="createForm.account" placeholder="邮箱或手机号" maxlength="255" />
        </el-form-item>
        <el-form-item v-if="createMode === 'new'" label="邮箱（与手机号至少填写一项）">
          <el-input v-model="createForm.email" placeholder="name@example.com" maxlength="255" />
        </el-form-item>
        <el-form-item v-if="createMode === 'new'" label="手机号（与邮箱至少填写一项）">
          <el-input v-model="createForm.phone" placeholder="11 位手机号" maxlength="11" />
        </el-form-item>
        <el-form-item v-if="createMode === 'new'" label="显示名称（选填）">
          <el-input v-model="createForm.displayName" placeholder="用户在系统内显示的名称" maxlength="128" />
        </el-form-item>
        <el-form-item v-if="createMode === 'new'" label="初始密码" required>
          <el-input
            v-model="createForm.password"
            data-action="create-password-input"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="至少 8 个字符"
            maxlength="255"
          />
          <div class="field-hint">请通过安全渠道告知用户，建议首次登录后立即修改。</div>
        </el-form-item>
        <div v-else class="field-hint">已有账号将沿用原登录凭据，不会重置密码或个人资料。</div>
        <el-form-item label="初始角色（选填）">
          <el-checkbox-group v-model="createForm.roleIds" class="role-checks">
            <el-checkbox v-for="role in allRoles" :key="role.id" :value="role.id">
              <span class="role-option">
                <span class="role-name">{{ role.name }}</span>
                <span class="role-desc">{{ role.description || role.code }}</span>
              </span>
            </el-checkbox>
          </el-checkbox-group>
          <div class="field-hint">不选择角色时，用户会以零权限状态加入当前租户。</div>
        </el-form-item>
        <el-form-item v-if="createNeedsCompany" label="所属公司" required>
          <el-select v-model="createForm.companyId" placeholder="请选择所属公司" style="width: 100%">
            <el-option v-for="option in selectableCompanies" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialogVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="createSubmitting"
          data-action="submit-create-user"
          @click="submitCreate"
        >
          {{ createMode === "existing" ? "邀请" : "创建" }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="roleDialogVisible" title="编辑用户" width="560px">
      <el-alert
        v-if="roleFormError"
        :title="roleFormError"
        type="error"
        :closable="false"
        show-icon
        class="form-error"
      />
      <el-form v-if="editingMember" label-position="top" @submit.prevent="saveRoles">
        <el-form-item label="显示名称">
          <el-input v-model="editForm.displayName" data-action="edit-display-name" maxlength="128" />
        </el-form-item>
        <div class="account-grid">
          <el-form-item label="邮箱">
            <el-input v-model="editForm.email" data-action="edit-email" maxlength="255" placeholder="name@example.com" />
          </el-form-item>
          <el-form-item label="手机号">
            <el-input v-model="editForm.phone" data-action="edit-phone" maxlength="11" placeholder="11 位手机号" />
          </el-form-item>
        </div>
        <p class="field-hint account-hint">邮箱和手机号至少填写一项。修改后会改变登录账号；共享账号的登录资料由平台管理员修改。</p>
        <el-form-item label="角色">
          <p class="field-hint role-hint">保存后整体覆盖当前绑定。</p>
          <el-checkbox-group v-model="selectedRoleIds" class="role-checks">
            <el-checkbox v-for="role in allRoles" :key="role.id" :value="role.id">
              <span class="role-option">
                <span class="role-name">{{ role.name }}</span>
                <span class="role-desc">{{ role.description || role.code }}</span>
              </span>
            </el-checkbox>
          </el-checkbox-group>
        </el-form-item>
        <el-form-item v-if="editNeedsCompany" label="所属公司" required>
          <el-select v-model="editCompanyId" placeholder="请选择所属公司" style="width: 100%">
            <el-option v-for="option in selectableCompanies" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="roleSubmitting" @click="roleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="roleSubmitting" data-action="submit-edit-user" @click="saveRoles">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="resetDialogVisible"
      title="重置密码"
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
      <p v-if="resettingMember" class="dialog-hint">
        为 <strong>{{ resettingMember.display_name || resettingMember.email || resettingMember.phone }}</strong>
        设置新密码。成功后该账号的所有会话将退出；请通过安全渠道告知用户新密码。
        跨租户或具有平台角色的账号需由平台管理员处理。
      </p>
      <el-form label-position="top" @submit.prevent="submitPasswordReset">
        <el-form-item label="新密码" required>
          <el-input
            v-model="resetForm.password"
            data-action="reset-password-input"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="至少 8 个字符"
            maxlength="255"
          />
        </el-form-item>
        <el-form-item label="确认新密码" required>
          <el-input
            v-model="resetForm.confirmation"
            data-action="reset-password-confirmation"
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
          data-action="submit-password-reset"
          @click="submitPasswordReset"
        >
          确认重置
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.create-button {
  margin-left: auto;
}

.role-summary {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.account-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.field-hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
  line-height: 1.5;
}

.account-hint {
  margin: -6px 0 16px;
}

.role-hint {
  margin-bottom: 8px;
}

.role-checks {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.role-checks :deep(.el-checkbox) {
  display: flex;
  align-items: flex-start;
  height: auto;
  margin-right: 0;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  white-space: normal;
}

.role-checks :deep(.el-checkbox.is-checked) {
  border-color: var(--color-primary);
  background: var(--color-primary-light);
}

.role-checks :deep(.el-checkbox__input) {
  margin-top: 2px;
}

.role-checks :deep(.el-checkbox__label) {
  flex: 1;
  min-width: 0;
  white-space: normal;
  line-height: 1.4;
}

.role-option {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.role-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.role-desc {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}

.dialog-hint {
  margin: 0 0 var(--spacing-card);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
</style>
