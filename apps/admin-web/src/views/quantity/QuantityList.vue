<script setup lang="ts">
import { onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { useQuantityStore } from "../../stores/quantity";

const store = useQuantityStore();
const router = useRouter();
const keyword = ref("");
const status = ref("");

function search() {
  void store.loadSheets({
    keyword: keyword.value || undefined,
    status: status.value || undefined,
  });
}

function statusLabel(value: string) {
  return value === "sync_failed" ? "同步失败" : "进行中";
}

function statusType(value: string) {
  return value === "sync_failed" ? "danger" : "success";
}

onMounted(search);
</script>

<template>
  <div class="ops-page quantity-list-page">
    <div>
      <h1 class="page-title">算量单列表</h1>
      <p class="page-subtitle">查看 SU 同步的项目模型、运营版本与材料匹配进度。</p>
    </div>

    <section class="content-panel">
      <div class="filter-bar">
        <el-input
          v-model="keyword"
          clearable
          placeholder="搜索项目名称或编号"
          style="width: 220px"
          @keyup.enter="search"
        />
        <el-select
          v-model="status"
          clearable
          placeholder="全部状态"
          style="width: 130px"
          @change="search"
        >
          <el-option label="进行中" value="active" />
          <el-option label="同步失败" value="sync_failed" />
        </el-select>
        <el-button type="primary" @click="search">查询</el-button>
      </div>
    </section>

    <section class="content-panel">
      <el-alert
        v-if="store.error"
        :title="store.error"
        class="table-error"
        show-icon
        type="error"
      />
      <el-table
        v-loading="store.listLoading"
        :data="store.sheets"
        class="data-table"
        empty-text="暂无算量单"
        size="small"
        style="width: 100%"
      >
        <el-table-column label="项目" min-width="240">
          <template #default="{ row }">
            <div class="project-cell">
              <span class="project-name">{{ row.name }}</span>
              <span class="code-text">{{ row.project_code }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="当前模型版本" min-width="140">
          <template #default="{ row }">模型 V{{ row.latest_model_version_no ?? "--" }}</template>
        </el-table-column>
        <el-table-column label="当前运营版本" min-width="140">
          <template #default="{ row }">运营 V{{ row.latest_operation_version_no ?? "--" }}</template>
        </el-table-column>
        <el-table-column label="同步状态" min-width="120">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="关联方案" min-width="120">--</el-table-column>
        <el-table-column label="操作" min-width="320">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" @click="router.push(`/supply/quantities/${row.id}`)">查看详情</el-button>
              <el-button link type="primary" data-action="material-matching" @click="router.push(`/supply/quantities/${row.id}/material-matching`)">物料匹配</el-button>
              <el-button link type="primary" data-action="versions" @click="router.push(`/supply/quantities/${row.id}/versions`)">版本管理</el-button>
              <el-button link type="primary" data-action="exports" @click="router.push(`/supply/quantities/${row.id}/exports`)">导出管理</el-button>
              <el-button link type="primary" data-action="sync-failures" @click="router.push(`/supply/quantities/${row.id}/sync-failures`)">同步异常</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.quantity-list-page {
  gap: var(--spacing-section);
}

.table-error {
  margin-bottom: 12px;
}

.project-cell {
  display: grid;
  gap: 3px;
}

.project-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.operation-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
}
</style>
