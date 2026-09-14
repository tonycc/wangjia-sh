<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useIdentityStore } from "../../stores/identity";
import {
  createTenantUser,
  getErrorMessage,
  listTenantMembers,
  listTenantRoles,
  setMemberRoles,
  type MemberInfo,
  type RoleItem,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";

type StatusFilter = "all" | "active" | "disabled";

const identity = useIdentityStore();
const members = ref<MemberInfo[]>([]);
const allRoles = ref<RoleItem[]>([]);
const loading = ref(false);
const errorMsg = ref("");
const successMsg = ref("");

const keyword = ref("");
const appliedKeyword = ref("");
const statusFilter = ref<StatusFilter>("all");
const roleFilter = ref("");

const createDialogVisible = ref(false);
const createSubmitting = ref(false);
const createFormError = ref("");
const createForm = reactive({
  email: "",
  username: "",
  displayName: "",
  password: "",
  roleIds: [] as string[],
});

const roleDialogVisible = ref(false);
const roleSubmitting = ref(false);
const roleFormError = ref("");
const editingMember = ref<MemberInfo | null>(null);
const selectedRoleIds = ref<string[]>([]);

const canInvite = computed(() => identity.hasPermission("tenant:invite"));
const canManageRoles = computed(() => identity.hasPermission("tenant:member:manage"));

const statusTabs = computed(() => [
  { key: "all" as const, label: "全部", count: members.value.length },
  {
    key: "active" as const,
    label: "正常",
    count: members.value.filter((member) => member.status === "active").length,
  },
  {
    key: "disabled" as const,
    label: "非正常",
    count: members.value.filter((member) => member.status !== "active").length,
  },
]);

const filteredMembers = computed(() => {
  const query = appliedKeyword.value.toLocaleLowerCase();
  return members.value.filter((member) => {
    const matchesStatus = statusFilter.value === "all"
      || (statusFilter.value === "active" && member.status === "active")
      || (statusFilter.value === "disabled" && member.status !== "active");
    const matchesRole = !roleFilter.value || member.roles.includes(roleFilter.value);
    const matchesKeyword = !query || [member.display_name, member.username, member.email]
      .some((value) => value?.toLocaleLowerCase().includes(query));
    return matchesStatus && matchesRole && matchesKeyword;
  });
});
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedMembers,
} = useLocalPagination(filteredMembers, [appliedKeyword, statusFilter, roleFilter]);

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
}

function formatDateTime(value: string | null): string {
  if (!value) return "—";
  return value.replace("T", " ").replace("Z", "").slice(0, 16);
}

function statusLabel(status: string): string {
  if (status === "active") return "正常";
  if (status === "disabled") return "已停用";
  return status;
}

function roleName(code: string): string {
  return allRoles.value.find((role) => role.code === code)?.name || code;
}

function resetCreateForm() {
  createForm.email = "";
  createForm.username = "";
  createForm.displayName = "";
  createForm.password = "";
  createForm.roleIds = [];
  createFormError.value = "";
}

function openCreate() {
  resetCreateForm();
  createDialogVisible.value = true;
}

async function submitCreate() {
  const tenantId = identity.tenantId;
  if (!tenantId) return;
  const email = createForm.email.trim();
  if (!/^\S+@\S+\.\S+$/.test(email)) {
    createFormError.value = "请输入有效的邮箱地址";
    return;
  }
  if (createForm.password.length < 8) {
    createFormError.value = "初始密码至少需要 8 个字符";
    return;
  }
  createSubmitting.value = true;
  createFormError.value = "";
  try {
    const member = await createTenantUser(tenantId, {
      email,
      username: createForm.username.trim() || null,
      display_name: createForm.displayName.trim() || null,
      password: createForm.password,
      role_ids: createForm.roleIds,
    });
    createDialogVisible.value = false;
    successMsg.value = `用户「${member.display_name || member.email}」创建成功`;
    await load();
  } catch (error) {
    const message = getErrorMessage(error);
    createFormError.value = message.includes("IDENTITY_USER_EXISTS")
      ? "邮箱或用户名已被使用，请更换后重试"
      : message;
  } finally {
    createSubmitting.value = false;
  }
}

function openRoleBinding(member: MemberInfo) {
  editingMember.value = member;
  selectedRoleIds.value = allRoles.value
    .filter((role) => member.roles.includes(role.code))
    .map((role) => role.id);
  roleFormError.value = "";
  roleDialogVisible.value = true;
}

async function saveRoles() {
  const tenantId = identity.tenantId;
  const member = editingMember.value;
  if (!tenantId || !member) return;
  roleSubmitting.value = true;
  roleFormError.value = "";
  try {
    await setMemberRoles(tenantId, member.identity_user_id, selectedRoleIds.value);
    roleDialogVisible.value = false;
    successMsg.value = `用户「${member.display_name || member.email}」的角色已更新`;
    await load();
  } catch (error) {
    const message = getErrorMessage(error);
    roleFormError.value = message.includes("LAST_TENANT_ADMIN_REQUIRED")
      ? "不能移除最后一个租户管理员，每个租户至少需要一名管理员。"
      : message;
  } finally {
    roleSubmitting.value = false;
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
          placeholder="搜索姓名、用户名或邮箱"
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
        empty-text="暂无符合条件的用户"
        style="width: 100%"
      >
        <el-table-column label="用户" min-width="220">
          <template #default="{ row }">
            <div class="user-cell">
              <span class="user-name">{{ row.display_name || row.username || row.email }}</span>
              <span class="muted">{{ row.email }}</span>
              <span v-if="row.username" class="code-text">@{{ row.username }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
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
        <el-table-column label="角色" min-width="210">
          <template #default="{ row }">
            <span v-if="row.roles.length === 0" class="muted">未分配角色</span>
            <el-tag
              v-for="roleCode in row.roles"
              v-else
              :key="roleCode"
              size="small"
              disable-transitions
              class="role-tag"
            >
              {{ roleName(roleCode) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="安全" width="110">
          <template #default="{ row }">
            <el-tag
              :type="row.mfa_enabled ? 'success' : 'info'"
              size="small"
              disable-transitions
            >
              {{ row.mfa_enabled ? "MFA 已开启" : "未开启 MFA" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近登录" width="150">
          <template #default="{ row }">{{ row.last_login_at ? formatDateTime(row.last_login_at) : "从未登录" }}</template>
        </el-table-column>
        <el-table-column label="加入时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.joined_at) }}</template>
        </el-table-column>
        <el-table-column v-if="canManageRoles" label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              data-action="edit-user-roles"
              @click="openRoleBinding(row)"
            >
              编辑角色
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
        <el-form-item label="邮箱" required>
          <el-input v-model="createForm.email" placeholder="name@example.com" maxlength="255" />
        </el-form-item>
        <el-form-item label="用户名（选填）">
          <el-input v-model="createForm.username" placeholder="用于账号登录" maxlength="64" />
        </el-form-item>
        <el-form-item label="显示名称（选填）">
          <el-input v-model="createForm.displayName" placeholder="用户在系统内显示的名称" maxlength="128" />
        </el-form-item>
        <el-form-item label="初始密码" required>
          <el-input
            v-model="createForm.password"
            type="password"
            show-password
            autocomplete="new-password"
            placeholder="至少 8 个字符"
            maxlength="255"
          />
          <div class="field-hint">请通过安全渠道告知用户，建议首次登录后立即修改。</div>
        </el-form-item>
        <el-form-item label="初始角色（选填）">
          <el-checkbox-group v-model="createForm.roleIds" class="role-checks">
            <el-checkbox v-for="role in allRoles" :key="role.id" :value="role.id">
              <span class="role-label">
                {{ role.name }}
                <span class="muted">{{ role.description || role.code }}</span>
              </span>
            </el-checkbox>
          </el-checkbox-group>
          <div class="field-hint">不选择角色时，用户会以零权限状态加入当前租户。</div>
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
          创建
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="roleDialogVisible" title="编辑用户角色" width="500px">
      <el-alert
        v-if="roleFormError"
        :title="roleFormError"
        type="error"
        :closable="false"
        show-icon
        class="form-error"
      />
      <div v-if="editingMember">
        <p class="dialog-hint">
          为 <strong>{{ editingMember.display_name || editingMember.email }}</strong> 选择角色。
          保存后将整体覆盖该用户当前的角色绑定。
        </p>
        <el-checkbox-group v-model="selectedRoleIds" class="role-checks">
          <el-checkbox v-for="role in allRoles" :key="role.id" :value="role.id">
            <span class="role-label">
              {{ role.name }}
              <span class="muted">{{ role.description || role.code }}</span>
            </span>
          </el-checkbox>
        </el-checkbox-group>
      </div>
      <template #footer>
        <el-button @click="roleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="roleSubmitting" @click="saveRoles">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.create-button {
  margin-left: auto;
}

.user-cell {
  display: grid;
  gap: calc(var(--spacing-card) / 4);
}

.user-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.role-tag {
  margin: calc(var(--spacing-card) / 4) calc(var(--spacing-card) / 4) calc(var(--spacing-card) / 4) 0;
}

.role-checks {
  display: grid;
  gap: calc(var(--spacing-card) / 2);
  width: 100%;
}

.role-label {
  display: inline-flex;
  align-items: center;
  gap: calc(var(--spacing-card) / 2);
}

.dialog-hint {
  margin: 0 0 var(--spacing-card);
  color: var(--color-text-secondary);
  line-height: 1.6;
}
</style>
