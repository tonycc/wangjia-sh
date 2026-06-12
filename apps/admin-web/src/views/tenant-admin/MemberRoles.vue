<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import {
  listTenantMembers,
  listTenantRoles,
  setMemberRoles,
  getErrorMessage,
  type MemberInfo,
  type RoleItem,
} from "../../api/client";

const identity = useIdentityStore();
const members = ref<MemberInfo[]>([]);
const allRoles = ref<RoleItem[]>([]);
const loading = ref(false);
const errorMsg = ref("");

const roleDialogVisible = ref(false);
const editingMember = ref<MemberInfo | null>(null);
const selectedRoleIds = ref<string[]>([]);

async function load() {
  const tid = identity.tenantId;
  if (!tid) return;
  loading.value = true;
  try {
    const [rolesResp, membersResp] = await Promise.all([
      listTenantRoles(tid),
      listTenantMembers(tid),
    ]);
    allRoles.value = rolesResp.roles;
    members.value = membersResp.members;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  } finally {
    loading.value = false;
  }
}

function openRoleBinding(member: MemberInfo) {
  editingMember.value = member;
  // Find current role IDs from role code names
  const currentRoleIds = allRoles.value
    .filter((r) => member.roles.includes(r.code))
    .map((r) => r.id);
  selectedRoleIds.value = [...currentRoleIds];
  roleDialogVisible.value = true;
}

function toggleRole(roleId: string) {
  const idx = selectedRoleIds.value.indexOf(roleId);
  if (idx >= 0) {
    selectedRoleIds.value.splice(idx, 1);
  } else {
    selectedRoleIds.value.push(roleId);
  }
}

async function saveRoles() {
  const tid = identity.tenantId;
  const member = editingMember.value;
  if (!tid || !member) return;

  try {
    await setMemberRoles(tid, member.identity_user_id, selectedRoleIds.value);
    roleDialogVisible.value = false;
    await load();
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
    if (errorMsg.value.includes("LAST_TENANT_ADMIN_REQUIRED")) {
      ElMessageBox.alert(
        "不能移除最后一个租户管理员，每个租户至少需要一名管理员。",
        "操作被拒绝",
        { confirmButtonText: "知道了", type: "warning" },
      );
    }
  }
}

function isTenantAdmin(member: MemberInfo) {
  return member.roles.includes("tenant-admin");
}

onMounted(load);
</script>

<template>
  <div class="member-mgmt">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">成员授权</h2>
        <p class="page-subtitle">管理本租户成员及其角色绑定</p>
      </div>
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
      <el-table :data="members" v-loading="loading" style="width: 100%">
        <el-table-column label="成员" min-width="180">
          <template #default="{ row }">
            <div>
              <div class="member-name">
                {{ row.display_name || row.username || row.email }}
                <el-tag v-if="isTenantAdmin(row)" size="small" type="warning" class="ml-8">
                  管理员
                </el-tag>
              </div>
              <div class="member-meta">{{ row.email }}</div>
              <div v-if="row.username" class="member-meta">用户名: {{ row.username }}</div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag v-if="row.status === 'active'" type="success" size="small">活跃</el-tag>
            <el-tag v-else type="info" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="角色" min-width="200">
          <template #default="{ row }">
            <el-tag v-if="row.roles.length === 0" type="info" size="small">无角色</el-tag>
            <el-tag
              v-for="r in row.roles"
              :key="r"
              size="small"
              class="role-tag"
            >
              {{ r }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="MFA" width="70" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.mfa_enabled" type="success" size="small">已开</el-tag>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="最近登录" width="140">
          <template #default="{ row }">
            {{ row.last_login_at ? new Date(row.last_login_at).toLocaleString() : "从未登录" }}
          </template>
        </el-table-column>
        <el-table-column label="加入时间" width="140">
          <template #default="{ row }">
            {{ row.joined_at ? new Date(row.joined_at).toLocaleString() : "-" }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button size="small" @click="openRoleBinding(row)">
              编辑角色
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- Role binding dialog -->
    <el-dialog
      v-model="roleDialogVisible"
      title="编辑成员角色"
      width="480px"
    >
      <div v-if="editingMember" class="role-dialog">
        <p class="dialog-hint">
          为 <strong>{{ editingMember.display_name || editingMember.email }}</strong> 选择角色。
          保存后将<strong>整体覆盖</strong>该成员当前的角色绑定。
        </p>
        <el-checkbox-group class="role-checks">
          <el-checkbox
            v-for="role in allRoles"
            :key="role.id"
            :model-value="selectedRoleIds.includes(role.id)"
            @change="toggleRole(role.id)"
          >
            <span class="role-label">
              {{ role.name }}
              <el-tag v-if="role.is_system" size="small" type="info">系统</el-tag>
            </span>
          </el-checkbox>
        </el-checkbox-group>
      </div>
      <template #footer>
        <el-button @click="roleDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveRoles">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.member-mgmt {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.member-name {
  font-weight: 600;
  color: #202722;
}
.member-meta {
  font-size: 12px;
  color: #667166;
}
.text-muted {
  color: #9CA3AF;
}
.role-tag {
  margin: 2px 4px 2px 0;
}
.ml-8 {
  margin-left: 8px;
}
.mb-16 {
  margin-bottom: 0;
}
.dialog-hint {
  font-size: 14px;
  color: #667166;
  margin: 0 0 20px;
  line-height: 1.5;
}
.role-checks {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.role-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
</style>
