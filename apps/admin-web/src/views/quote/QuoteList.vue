<script setup lang="ts">
import { ref, onMounted, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessageBox } from "element-plus";
import { useQuoteStore } from "../../stores/quote";
import { useIdentityStore } from "../../stores/identity";
import { getErrorMessage } from "../../api/client";

const router = useRouter();
const store = useQuoteStore();
const identity = useIdentityStore();

const localKeyword = ref(store.keyword);
const localStatus = ref(store.statusFilter);

const canWrite = identity.hasPermission("quote:write");

async function doSearch() {
  store.page = 1;
  await store.fetchList();
}

async function resetFilters() {
  localKeyword.value = "";
  localStatus.value = "";
  store.resetFilters();
  await store.fetchList();
}

function handlePageChange(p: number) {
  store.page = p;
  store.fetchList();
}

function handlePageSizeChange(s: number) {
  store.pageSize = s;
  store.page = 1;
  store.fetchList();
}

function goDetail(row: { id: string }) {
  router.push(`/supply/quote/${encodeURIComponent(row.id)}`);
}

async function handleArchive(row: { id: string; name: string }) {
  try {
    await ElMessageBox.confirm(
      `确定要归档报价项目「${row.name}」吗？归档后仍在列表中可见。`,
      "归档确认",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await store.archive(row.id);
    await store.fetchList();
  } catch (err) {
    ElMessageBox.alert(getErrorMessage(err), "操作失败");
  }
}

async function handleDelete(row: { id: string; name: string }) {
  try {
    await ElMessageBox.confirm(
      `确定要删除报价项目「${row.name}」吗？此操作不可撤销。`,
      "删除确认",
      { confirmButtonText: "确定删除", cancelButtonText: "取消", type: "error" },
    );
  } catch {
    return;
  }
  try {
    await store.remove(row.id);
  } catch (err) {
    ElMessageBox.alert(getErrorMessage(err), "操作失败");
  }
}

function statusTagType(status: string): "success" | "info" | "warning" {
  if (status === "active") return "success";
  if (status === "archived") return "info";
  return "warning";
}

function statusLabel(status: string): string {
  if (status === "active") return "活跃";
  if (status === "archived") return "已归档";
  return status;
}

function formatTime(t: string | null | undefined): string {
  if (!t) return "-";
  return new Date(t).toLocaleString();
}

// Sync local filter state to store when they change
watch(localKeyword, (val) => {
  store.keyword = val;
});
watch(localStatus, (val) => {
  store.statusFilter = val;
});

onMounted(() => {
  store.fetchList();
});
</script>

<template>
  <div class="quote-list-page">
    <div class="ops-toolbar">
      <div>
        <h2 class="page-title">报价管理</h2>
        <p class="page-subtitle">管理客户的报价项目及材料清单</p>
      </div>
    </div>

    <el-alert
      v-if="store.error"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />

    <div class="content-panel">
      <div class="filter-bar">
        <el-input
          v-model="localKeyword"
          placeholder="搜索项目名称 / 客户名称 / 编号"
          clearable
          style="width: 280px"
          @keyup.enter="doSearch"
        />
        <el-select
          v-model="localStatus"
          placeholder="全部状态"
          clearable
          style="width: 140px"
          @change="doSearch"
        >
          <el-option label="全部" value="" />
          <el-option label="活跃" value="active" />
          <el-option label="已归档" value="archived" />
        </el-select>
        <el-button type="primary" @click="doSearch">搜索</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </div>
    </div>

    <div class="content-panel">
      <el-table
        :data="store.quotes"
        v-loading="store.listLoading"
        style="width: 100%"
        @row-click="(row: any) => goDetail(row)"
      >
        <el-table-column prop="code" label="编号" width="160">
          <template #default="{ row }">
            <span class="code-text">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="项目名称" min-width="160" />
        <el-table-column prop="client_name" label="客户" width="140" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">
            {{ formatTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column v-if="canWrite" label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'active'"
              size="small"
              type="warning"
              text
              @click.stop="handleArchive(row)"
            >
              归档
            </el-button>
            <el-button
              size="small"
              type="danger"
              text
              @click.stop="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <el-empty
        v-if="store.quotes.length === 0 && !store.listLoading"
        description="暂无报价项目"
      />

      <div v-if="store.total > 0" class="pagination-wrap">
        <el-pagination
          :current-page="store.page"
          :page-size="store.pageSize"
          :total="store.total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="handlePageChange"
          @size-change="handlePageSizeChange"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.quote-list-page {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.pagination-wrap {
  margin-top: 18px;
  display: flex;
  justify-content: flex-end;
}
</style>
