<script setup lang="ts">
import { ref, onMounted } from "vue";
import { ElMessageBox } from "element-plus";
import { useAuthStore } from "../../stores/auth";
import {
  listMySessions,
  revokeMySession,
  getErrorMessage,
  type SessionItem,
} from "../../api/client";
import { useLocalPagination } from "../../composables/useLocalPagination";

const auth = useAuthStore();
const sessions = ref<SessionItem[]>([]);
const loading = ref(false);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedSessions,
} = useLocalPagination(sessions);

async function load() {
  loading.value = true;
  try {
    const resp = await listMySessions();
    sessions.value = resp.sessions;
  } catch {
    sessions.value = [];
  } finally {
    loading.value = false;
  }
}

async function revoke(session: SessionItem) {
  try {
    await ElMessageBox.confirm(
      `确定要吊销此会话吗？${session.is_current ? "（当前会话将被登出）" : ""}`,
      "吊销会话",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await revokeMySession(session.id);
    if (session.is_current) {
      await auth.logout();
      window.location.assign("/login");
    } else {
      await load();
    }
  } catch (err) {
    ElMessageBox.alert(getErrorMessage(err), "操作失败");
  }
}

onMounted(load);
</script>

<template>
  <div class="ops-page">
    <div class="content-panel">
      <el-table :data="pagedSessions" v-loading="loading" class="data-table" empty-text="暂无会话" style="width: 100%">
        <el-table-column prop="client_type" label="客户端类型" width="100" />
        <el-table-column prop="device_label" label="设备" />
        <el-table-column label="IP 地址" width="140">
          <template #default="{ row }">{{ row.ip_address || "-" }}</template>
        </el-table-column>
        <el-table-column label="登录时间" width="180">
          <template #default="{ row }">{{ row.issued_at ? new Date(row.issued_at).toLocaleString() : "-" }}</template>
        </el-table-column>
        <el-table-column label="过期时间" width="180">
          <template #default="{ row }">{{ row.expires_at ? new Date(row.expires_at).toLocaleString() : "-" }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag v-if="row.is_current" type="success" size="small">当前</el-tag>
            <el-tag v-else-if="row.revoked_at" type="danger" size="small">已吊销</el-tag>
            <el-tag v-else type="info" size="small">活跃</el-tag>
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
