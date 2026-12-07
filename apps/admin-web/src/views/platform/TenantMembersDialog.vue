<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ElMessageBox } from "element-plus";
import {
  deleteTenantMember,
  getErrorMessage,
  listTenantMembers,
  listTenantRoles,
  type MemberInfo,
  type RoleItem,
  type TenantManagementInfo,
} from "../../api/client";

const props = defineProps<{
  modelValue: boolean;
  tenant: TenantManagementInfo | null;
  canManageMemberships: boolean;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: boolean];
  changed: [message: string];
}>();

const loading = ref(false);
const removingId = ref<string | null>(null);
const errorMsg = ref("");
const keyword = ref("");
const members = ref<MemberInfo[]>([]);
const roles = ref<RoleItem[]>([]);
let loadSequence = 0;

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value),
});

const roleNames = computed(() => new Map(roles.value.map((role) => [role.code, role.name])));

const filteredMembers = computed(() => {
  const query = keyword.value.trim().toLocaleLowerCase();
  if (!query) return members.value;
  return members.value.filter((member) => [member.display_name, member.email, member.phone]
    .some((value) => value?.toLocaleLowerCase().includes(query)));
});

function memberLabel(member: MemberInfo): string {
  return member.display_name || member.email || member.phone || member.identity_user_id;
}

function memberStatus(member: MemberInfo): string {
  return member.identity_status === "disabled" ? "disabled" : member.status;
}

function formatRoles(member: MemberInfo): string {
  if (!member.roles.length) return "零权限";
  return member.roles.map((code) => roleNames.value.get(code) || code).join("、");
}

async function loadMembers() {
  const tenantId = props.tenant?.id;
  if (!tenantId) {
    members.value = [];
    roles.value = [];
    return;
  }
  const requestId = ++loadSequence;
  loading.value = true;
  errorMsg.value = "";
  try {
    const [membersResp, rolesResp] = await Promise.all([
      listTenantMembers(tenantId),
      listTenantRoles(tenantId),
    ]);
    if (requestId !== loadSequence) return;
    members.value = membersResp.members;
    roles.value = rolesResp.roles;
  } catch (error) {
    if (requestId !== loadSequence) return;
    errorMsg.value = getErrorMessage(error, "租户成员加载失败");
  } finally {
    if (requestId === loadSequence) loading.value = false;
  }
}

watch(
  () => [props.modelValue, props.tenant?.id] as const,
  ([open]) => {
    if (open) {
      keyword.value = "";
      void loadMembers();
    }
  },
);

async function removeMember(member: MemberInfo) {
  const tenant = props.tenant;
  if (!tenant || !props.canManageMemberships || removingId.value) return;
  const label = memberLabel(member);
  try {
    await ElMessageBox.confirm(
      `确定将「${label}」移出租户「${tenant.name}」吗？该用户在该租户的会话将立即退出，账号本身仍保留。`,
      "移出租户成员",
      { confirmButtonText: "移出", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  removingId.value = member.identity_user_id;
  errorMsg.value = "";
  try {
    await deleteTenantMember(tenant.id, member.identity_user_id);
    await loadMembers();
    emit("changed", `已将「${label}」移出租户「${tenant.name}」`);
  } catch (error) {
    errorMsg.value = getErrorMessage(error, "移出租户成员失败");
  } finally {
    removingId.value = null;
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="tenant ? `租户成员 · ${tenant.name}` : '租户成员'"
    width="720px"
  >
    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      class="dialog-alert"
      @close="errorMsg = ''"
    />
    <div class="dialog-toolbar">
      <el-input
        v-model="keyword"
        clearable
        placeholder="搜索姓名、邮箱或手机号"
        data-action="platform-tenant-members-search"
        style="width: 260px"
      />
    </div>
    <el-table v-loading="loading" :data="filteredMembers" border empty-text="该租户暂无成员">
      <el-table-column label="姓名" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">
          {{ row.display_name || "—" }}
        </template>
      </el-table-column>
      <el-table-column label="登录账号" min-width="200" show-overflow-tooltip>
        <template #default="{ row }">
          {{ [row.email, row.phone].filter(Boolean).join(" / ") || "—" }}
        </template>
      </el-table-column>
      <el-table-column label="角色" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">
          {{ formatRoles(row) }}
        </template>
      </el-table-column>
      <el-table-column label="状态" width="84">
        <template #default="{ row }">
          <el-tag :type="memberStatus(row) === 'active' ? 'success' : 'info'" size="small">
            {{ memberStatus(row) === "active" ? "正常" : "已停用" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="canManageMemberships" label="操作" width="84" fixed="right">
        <template #default="{ row }">
          <el-button
            size="small"
            text
            type="danger"
            :loading="removingId === row.identity_user_id"
            data-action="platform-remove-tenant-member"
            @click="removeMember(row)"
          >
            移除
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.dialog-alert {
  margin-bottom: 12px;
}
.dialog-toolbar {
  margin-bottom: 12px;
}
</style>
