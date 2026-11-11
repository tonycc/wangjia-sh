<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessageBox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import {
  listTenantRoles,
  listTenantPermissions,
  createTenantRole,
  updateTenantRole,
  deleteTenantRole,
  getErrorMessage,
  type RoleItem,
  type PermissionInfo,
} from "../../api/client";
import RoleFormDialog from "../../components/identity/RoleFormDialog.vue";
import { useLocalPagination } from "../../composables/useLocalPagination";

const identity = useIdentityStore();
const roles = ref<RoleItem[]>([]);
const availablePermissions = ref<PermissionInfo[]>([]);
const loading = ref(false);
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const editingRole = ref<RoleItem | null>(null);
const errorMsg = ref("");
const successMsg = ref("");
const formError = ref("");
const submitting = ref(false);

const dialogInitialName = ref("");
const dialogInitialDescription = ref("");
const dialogInitialPermissions = ref<string[]>([]);
const dialogProfileLocked = ref(false);
const dialogLockedPermissions = ref<string[]>([]);
const dialogPermissionNote = ref("");
const BRAND_PARTY_PERMISSIONS = [
  "overview:read",
  "material:read",
  "material:own:write",
  "material:brand:manage",
  "material:product:manage",
];
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedRoles,
} = useLocalPagination(roles);

const dialogAvailablePermissions = computed(() => {
  if (editingRole.value?.code !== "brand-party") return availablePermissions.value;
  const allowed = new Set(BRAND_PARTY_PERMISSIONS);
  return availablePermissions.value.filter((permission) => allowed.has(permission.code));
});

async function load() {
  const tid = identity.tenantId;
  if (!tid) return;
  loading.value = true;
  try {
    const [rolesResp, permissionsResp] = await Promise.all([
      listTenantRoles(tid),
      listTenantPermissions(tid),
    ]);
    roles.value = rolesResp.roles;
    availablePermissions.value = permissionsResp.permissions;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  } finally {
    loading.value = false;
  }
}

function canEditSystemRolePermissions(role: RoleItem) {
  return role.is_system && (
    role.code === "project-ops" || role.code === "brand-party" || role.code === "design-supplier"
  );
}

function resetDialogLocks() {
  dialogProfileLocked.value = false;
  dialogLockedPermissions.value = [];
  dialogPermissionNote.value = "";
}

function openCreate() {
  dialogIsEdit.value = false;
  editingRole.value = null;
  dialogInitialName.value = "";
  dialogInitialDescription.value = "";
  dialogInitialPermissions.value = [];
  resetDialogLocks();
  formError.value = "";
  dialogVisible.value = true;
}

function openEdit(role: RoleItem) {
  dialogIsEdit.value = true;
  editingRole.value = role;
  dialogInitialName.value = role.name;
  dialogInitialDescription.value = role.description || "";
  dialogInitialPermissions.value = role.code === "brand-party"
    ? [...BRAND_PARTY_PERMISSIONS]
    : [...role.permissions];
  dialogProfileLocked.value = role.is_system;
  if (role.code === "brand-party") {
    dialogLockedPermissions.value = [...BRAND_PARTY_PERMISSIONS];
    dialogPermissionNote.value = "供应商必须保留材料库读取和本供应商维护权限，并固定包含概览、品牌管理和产品管理，不能授予其他权限。";
  } else if (role.code === "design-supplier") {
    dialogLockedPermissions.value = [];
    dialogPermissionNote.value = "设计供应商的权限独立于产品供应商。初始与供应商相同，可以按本企业调整。不能授予平台权限和成员、角色、邀请权限。";
  } else if (role.code === "project-ops") {
    dialogLockedPermissions.value = [];
    dialogPermissionNote.value = "公司数据范围仍由项目运营这个角色决定。不能授予平台权限和成员、角色、邀请权限。";
  } else {
    resetDialogLocks();
  }
  formError.value = "";
  dialogVisible.value = true;
}

function formatRoleError(err: unknown): string {
  const message = getErrorMessage(err);
  if (message.includes("PERMISSION_PROMOTION_DENIED")) {
    return "所选权限包含不可授予的管理权限，请刷新权限列表后重试。";
  }
  if (message.includes("SYSTEM_ROLE_PERMISSION_LOCKED")) {
    return "供应商必须保留材料库读取和本供应商维护权限，并固定包含概览、品牌管理和产品管理，不能授予其他权限。";
  }
  if (message.includes("SYSTEM_ROLE_IMMUTABLE")) {
    return "系统角色的名称和描述不能修改。";
  }
  if (message.includes("INVALID_PERMISSIONS")) {
    return "权限列表存在重复或无效数据，请重新选择。";
  }
  return message;
}

async function handleSubmit(data: {
  name: string; description: string; permissions: string[];
}) {
  const tid = identity.tenantId;
  if (!tid || submitting.value) return;
  submitting.value = true;
  formError.value = "";
  try {
    if (dialogIsEdit.value && editingRole.value) {
      await updateTenantRole(tid, editingRole.value.id, {
        name: data.name,
        description: data.description || null,
        permissions: data.permissions,
      });
    } else {
      await createTenantRole(tid, {
        name: data.name,
        description: data.description || undefined,
        permissions: data.permissions,
      });
    }
    dialogVisible.value = false;
    await load();
    successMsg.value = dialogIsEdit.value ? "角色更新成功" : "角色创建成功";
  } catch (err) {
    formError.value = formatRoleError(err);
  } finally {
    submitting.value = false;
  }
}

async function handleDelete(role: RoleItem) {
  const tid = identity.tenantId;
  if (!tid) return;
  try {
    await ElMessageBox.confirm(
      `确定要删除角色「${role.name}」吗？该操作会解除所有成员的此角色绑定。`,
      "删除角色",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await deleteTenantRole(tid, role.id);
    await load();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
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
      class="mb-16"
      @close="errorMsg = ''"
    />
    <el-alert
      v-if="successMsg"
      :title="successMsg"
      type="success"
      show-icon
      @close="successMsg = ''"
    />

    <div class="content-panel">
      <div class="panel-actions">
        <el-button type="primary" @click="openCreate">新建角色</el-button>
      </div>
      <el-table :data="pagedRoles" v-loading="loading" class="data-table" empty-text="暂无角色" style="width: 100%">
        <el-table-column prop="name" label="角色名称" min-width="140" />
        <el-table-column prop="code" label="Code" width="160" />
        <el-table-column label="类型" width="100">
          <template #default="{ row }">
            <el-tag v-if="row.is_system" type="info" size="small">系统</el-tag>
            <el-tag v-else type="success" size="small">自定义</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="权限点数" width="90">
          <template #default="{ row }">{{ row.permissions.length }}</template>
        </el-table-column>
        <el-table-column label="权限" min-width="200">
          <template #default="{ row }">
            <el-tag
              v-for="p in row.permissions"
              :key="p"
              size="small"
              class="perm-tag"
            >
              {{ p }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <template v-if="canEditSystemRolePermissions(row)">
              <el-button size="small" text @click="openEdit(row)">编辑权限</el-button>
            </template>
            <template v-else-if="row.is_system">
              <span class="muted">系统预设，不可修改</span>
            </template>
            <template v-else>
              <el-button size="small" text @click="openEdit(row)">编辑</el-button>
              <el-button size="small" text type="danger" @click="handleDelete(row)">
                删除
              </el-button>
            </template>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 个角色</span>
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
    </div>

    <RoleFormDialog
      v-model:visible="dialogVisible"
      :is-edit="dialogIsEdit"
      :initial-name="dialogInitialName"
      :initial-description="dialogInitialDescription"
      :initial-permissions="dialogInitialPermissions"
      :available-permissions="dialogAvailablePermissions"
      :submitting="submitting"
      :form-error="formError"
      :profile-locked="dialogProfileLocked"
      :locked-permissions="dialogLockedPermissions"
      :permission-note="dialogPermissionNote"
      @clear-error="formError = ''"
      @submit="handleSubmit"
    />
  </div>
</template>

<style scoped>
.perm-tag {
  margin: 2px 4px 2px 0;
}
.mb-16 {
  margin-bottom: 0;
}
</style>
