<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import {
  listTenantRoles,
  createTenantRole,
  updateTenantRole,
  deleteTenantRole,
  getErrorMessage,
  type RoleItem,
} from "../../api/client";
import RoleFormDialog from "../../components/identity/RoleFormDialog.vue";

const identity = useIdentityStore();
const roles = ref<RoleItem[]>([]);
const loading = ref(false);
const dialogVisible = ref(false);
const dialogIsEdit = ref(false);
const editingRole = ref<RoleItem | null>(null);
const errorMsg = ref("");

const dialogInitialCode = ref("");
const dialogInitialName = ref("");
const dialogInitialDescription = ref("");
const dialogInitialPermissions = ref<string[]>([]);

async function load() {
  const tid = identity.tenantId;
  if (!tid) return;
  loading.value = true;
  try {
    const resp = await listTenantRoles(tid);
    roles.value = resp.roles;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  dialogIsEdit.value = false;
  editingRole.value = null;
  dialogInitialCode.value = "";
  dialogInitialName.value = "";
  dialogInitialDescription.value = "";
  dialogInitialPermissions.value = [];
  dialogVisible.value = true;
}

function openEdit(role: RoleItem) {
  dialogIsEdit.value = true;
  editingRole.value = role;
  dialogInitialCode.value = role.code;
  dialogInitialName.value = role.name;
  dialogInitialDescription.value = role.description || "";
  dialogInitialPermissions.value = [...role.permissions];
  dialogVisible.value = true;
}

async function handleSubmit(data: {
  code: string; name: string; description: string; permissions: string[];
}) {
  const tid = identity.tenantId;
  if (!tid) return;
  try {
    if (dialogIsEdit.value && editingRole.value) {
      await updateTenantRole(tid, editingRole.value.id, {
        name: data.name,
        description: data.description || undefined,
        permissions: data.permissions,
      });
    } else {
      await createTenantRole(tid, {
        code: data.code,
        name: data.name,
        description: data.description || undefined,
        permissions: data.permissions,
      });
    }
    dialogVisible.value = false;
    await load();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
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
  <div class="role-mgmt">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">角色管理</h2>
        <p class="page-subtitle">管理本租户的自定义角色和权限组合</p>
      </div>
      <el-button type="primary" @click="openCreate">新建角色</el-button>
    </div>

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      class="mb-16"
      @close="errorMsg = ''"
    />

    <div class="content-panel">
      <el-table :data="roles" v-loading="loading" style="width: 100%">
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
        <el-table-column label="操作" width="160">
          <template #default="{ row }">
            <template v-if="row.is_system">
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
    </div>

    <RoleFormDialog
      v-model:visible="dialogVisible"
      :is-edit="dialogIsEdit"
      :initial-code="dialogInitialCode"
      :initial-name="dialogInitialName"
      :initial-description="dialogInitialDescription"
      :initial-permissions="dialogInitialPermissions"
      @submit="handleSubmit"
    />
  </div>
</template>

<style scoped>
.role-mgmt {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.perm-tag {
  margin: 2px 4px 2px 0;
}
.mb-16 {
  margin-bottom: 0;
}
</style>
