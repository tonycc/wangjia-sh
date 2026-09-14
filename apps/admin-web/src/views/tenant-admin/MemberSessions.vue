<script setup lang="ts">
import { ref, computed, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useIdentityStore } from "../../stores/identity";
import {
  listTenantMembers,
  listTenantMemberSessions,
  revokeTenantMemberSession,
  getErrorMessage,
  type SessionItem,
  type MemberInfo,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";

const identity = useIdentityStore();

const loading = ref(false);
const membersLoading = ref(false);
const errorMsg = ref("");

const members = ref<MemberInfo[]>([]);
const sessions = ref<SessionItem[]>([]);
const selectedMemberId = ref("");
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedSessions,
} = useLocalPagination(sessions, [selectedMemberId]);

async function loadMembers() {
  const tid = identity.tenantId;
  if (!tid) return;
  membersLoading.value = true;
  try {
    const resp = await listTenantMembers(tid);
    members.value = resp.members;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
  } finally {
    membersLoading.value = false;
  }
}

async function loadSessions() {
  const tid = identity.tenantId;
  if (!tid || !selectedMemberId.value) {
    sessions.value = [];
    return;
  }
  loading.value = true;
  errorMsg.value = "";
  try {
    const resp = await listTenantMemberSessions(tid, selectedMemberId.value);
    sessions.value = resp.sessions;
  } catch (err) {
    errorMsg.value = getErrorMessage(err);
    sessions.value = [];
  } finally {
    loading.value = false;
  }
}

function selectMember(memberId: string) {
  selectedMemberId.value = memberId;
  loadSessions();
}

async function revoke(session: SessionItem) {
  const tid = identity.tenantId;
  if (!tid) return;
  try {
    await ElMessageBox.confirm(
      `确定要吊销此会话吗？该用户将被强制登出。`,
      "吊销用户会话",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await revokeTenantMemberSession(tid, session.id);
    await loadSessions();
  } catch (err) {
    ElMessageBox.alert(getErrorMessage(err), "操作失败");
  }
}

function clientTypeLabel(type: string): string {
  if (type === "web") return "管理后台";
  if (type === "su-plugin") return "SU 插件";
  return type;
}

function clientTypeTagType(type: string): "primary" | "success" | "info" | "warning" {
  if (type === "web") return "primary";
  if (type === "su-plugin") return "success";
  return "info";
}

function findMemberName(memberId: string): string {
  const m = members.value.find((mb) => mb.identity_user_id === memberId);
  return m?.display_name || m?.email || memberId;
}

const emptyText = computed(() =>
  selectedMemberId.value ? "该用户暂无活跃会话" : "请选择一个用户以查看其会话",
);

onMounted(() => {
  loadMembers();
});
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

    <div class="content-panel">
      <div class="filter-bar">
        <el-select
          v-model="selectedMemberId"
          placeholder="选择用户..."
          clearable
          filterable
          style="width: 260px"
          :loading="membersLoading"
          @change="selectMember"
        >
          <el-option
            v-for="m in members"
            :key="m.identity_user_id"
            :label="m.display_name || m.email || m.identity_user_id"
            :value="m.identity_user_id"
          />
        </el-select>
        <span v-if="selectedMemberId" class="muted">
          用户：{{ findMemberName(selectedMemberId) }}
        </span>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="pagedSessions" v-loading="loading" class="data-table" :empty-text="emptyText" style="width: 100%">
        <el-table-column label="用户" min-width="140">
          <template #default="{ row }">
            {{ findMemberName(selectedMemberId) }}
          </template>
        </el-table-column>
        <el-table-column label="客户端类型" width="120">
          <template #default="{ row }">
            <el-tag :type="clientTypeTagType(row.client_type)" size="small">
              {{ clientTypeLabel(row.client_type) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="device_label" label="设备" width="180">
          <template #default="{ row }">
            {{ row.device_label || "-" }}
          </template>
        </el-table-column>
        <el-table-column label="IP 地址" width="150">
          <template #default="{ row }">
            {{ row.ip_address || "-" }}
          </template>
        </el-table-column>
        <el-table-column label="最近活跃" width="170">
          <template #default="{ row }">
            {{ row.last_seen_at ? new Date(row.last_seen_at).toLocaleString() : "-" }}
          </template>
        </el-table-column>
        <el-table-column label="过期时间" width="170">
          <template #default="{ row }">
            {{ row.expires_at ? new Date(row.expires_at).toLocaleString() : "-" }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag v-if="row.revoked_at" type="danger" size="small">已吊销</el-tag>
            <el-tag v-else type="success" size="small">活跃</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="!row.revoked_at"
              type="danger"
              size="small"
              text
              @click="revoke(row)"
            >
              吊销
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 条</span>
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
  </div>
</template>

<style scoped>
</style>
