<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { getErrorMessage } from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { OperationVersionProgress } from "../../quantity/quantity.types";
import VersionCompare from "./VersionCompare.vue";
import { useLocalPagination } from "../../composables/useLocalPagination";

const props = defineProps<{ sheetId: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();

const statusFilter = ref<string>("all");
const selectedForCompare = ref<string[]>([]);
const compareDialogVisible = ref(false);
const compareLoading = ref(false);

const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(
  () =>
    identity.hasPermission("quantity:price:read")
    && (identity.roles.length === 0 || identity.roles.includes("project-ops")),
);

const statusTabs = [
  { key: "all", label: "全部" },
  { key: "draft", label: "草稿" },
  { key: "published", label: "已发布" },
] as const;

const versionRows = computed(() => {
  const sheet = store.currentSheet;
  if (!sheet) return [];
  return sheet.operation_versions.map((operation, index) => {
    const model = sheet.model_versions.find((item) => item.id === operation.model_version_id);
    return { operation, model, isLatest: index === 0 };
  });
});

const displayedRows = computed(() =>
  versionRows.value.filter(
    (row) => statusFilter.value === "all" || row.operation.status === statusFilter.value,
  ),
);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedRows,
} = useLocalPagination(displayedRows, [statusFilter]);

function statusCount(key: string): number {
  if (key === "all") return versionRows.value.length;
  return versionRows.value.filter((row) => row.operation.status === key).length;
}

function isSelected(operationVersionId: string): boolean {
  return selectedForCompare.value.includes(operationVersionId);
}

function onToggleCompare(operationVersionId: string, checked: boolean): void {
  if (checked) {
    if (selectedForCompare.value.length < 2) {
      selectedForCompare.value = [...selectedForCompare.value, operationVersionId];
    }
  } else {
    selectedForCompare.value = selectedForCompare.value.filter((id) => id !== operationVersionId);
  }
}

function clearSelection(): void {
  selectedForCompare.value = [];
}

const canCompare = computed(() => selectedForCompare.value.length === 2);

async function openCompare(): Promise<void> {
  if (!canCompare.value) return;
  const [leftId, rightId] = selectedForCompare.value;
  compareLoading.value = true;
  try {
    await store.loadComparison(props.sheetId, leftId, rightId);
    compareDialogVisible.value = true;
  } finally {
    compareLoading.value = false;
  }
}

async function duplicateVersion(): Promise<void> {
  const latest = versionRows.value[0]?.operation;
  if (!latest) return;
  await store.createOperationVersion(
    props.sheetId,
    { model_version_id: latest.model_version_id, source_operation_version_id: latest.id },
    canReadPrices.value,
  );
}

function progressFor(operationVersionId: string): OperationVersionProgress | undefined {
  return store.operationProgress[operationVersionId];
}

async function onPublish(operationVersionId: string): Promise<void> {
  try {
    await ElMessageBox.confirm(
      "发布后该运营版本将不可再编辑，如需调整请复制新版本继续。",
      "发布运营版本",
      { confirmButtonText: "确认发布", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await store.publishVersion(props.sheetId, operationVersionId, canReadPrices.value);
    ElMessage.success("运营版本已发布");
  } catch (err) {
    ElMessage.error(getErrorMessage(err, "发布失败"));
  }
}

function openDetail(operationVersionId: string): void {
  void router.push({
    path: `/supply/quantities/${encodeURIComponent(props.sheetId)}`,
    query: { operationVersionId, from: "versions" },
  });
}

function openMaterialMatching(operationVersionId: string): void {
  void router.push({
    path: `/supply/quantities/${encodeURIComponent(props.sheetId)}/material-matching`,
    query: { operationVersionId },
  });
}

async function load(): Promise<void> {
  await store.loadDetail(props.sheetId, canReadPrices.value);
  await store.loadOperationProgress(props.sheetId);
  selectedForCompare.value = [];
}

onMounted(() => void load());
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div class="ops-page quantity-version-page">
    <section class="content-panel filter-panel">
      <div class="status-tabs">
        <button
          v-for="tab in statusTabs"
          :key="tab.key"
          class="status-tab"
          :class="{ active: statusFilter === tab.key }"
          @click="statusFilter = tab.key"
        >
          {{ tab.label }}
          <span class="tab-count">{{ statusCount(tab.key) }}</span>
        </button>
      </div>
      <div class="filter-row">
        <span v-if="selectedForCompare.length > 0" class="sel-info">
          已选 <b>{{ selectedForCompare.length }}</b>/2 个版本
        </span>
        <el-button
          v-if="selectedForCompare.length > 0"
          size="small"
          @click="clearSelection"
        >清除选择</el-button>
        <el-button
          v-if="selectedForCompare.length > 0"
          size="small"
          type="primary"
          :disabled="!canCompare"
          :loading="compareLoading"
          data-action="compare"
          @click="openCompare"
        >对比所选版本</el-button>
        <div class="filter-spacer"></div>
        <div class="filter-divider"></div>
        <el-button
          v-if="canWrite && versionRows.length > 0"
          type="primary"
          data-action="duplicate"
          @click="duplicateVersion"
        >复制运营版本</el-button>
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
        v-loading="store.detailLoading"
        :data="pagedRows"
        class="data-table"
        empty-text="暂无运营版本"
        size="small"
        style="width: 100%"
      >
        <el-table-column width="44" align="center" class-name="compare-col">
          <template #default="{ row }">
            <el-checkbox
              class="compare-checkbox"
              :model-value="isSelected(row.operation.id)"
              @update:model-value="(val: string | number | boolean) => onToggleCompare(row.operation.id, Boolean(val))"
            />
          </template>
        </el-table-column>
        <el-table-column label="运营版本" min-width="140">
          <template #default="{ row }">
            <div class="version-cell">
              <strong>运营 V{{ row.operation.version_no }}</strong>
              <el-tag v-if="row.isLatest" size="small" type="primary">当前</el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" min-width="100">
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="row.operation.status === 'published' ? 'success' : 'info'"
              disable-transitions
            >{{ row.operation.status === 'published' ? '已发布' : '草稿' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="物料匹配进度" min-width="160">
          <template #default="{ row }">
            <div class="match-progress" data-action="match-progress">
              <div class="match-progress-bar">
                <span class="match-progress-fill" :style="{ width: `${progressFor(row.operation.id)?.match_rate ?? 0}%` }"></span>
              </div>
              <small class="match-progress-text">
                {{ progressFor(row.operation.id)?.matched_part_count ?? 0 }}/{{ progressFor(row.operation.id)?.part_count ?? 0 }}
                · {{ progressFor(row.operation.id)?.match_rate ?? 0 }}%
              </small>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="模型版本" min-width="120">
          <template #default="{ row }">
            <span>模型 V{{ row.model?.version_no ?? '--' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <div class="operation-actions">
              <el-button link type="primary" size="small" data-action="detail" @click="openDetail(row.operation.id)">详情</el-button>
              <el-button
                v-if="row.operation.status === 'draft'"
                link
                type="primary"
                size="small"
                data-action="material-matching"
                @click="openMaterialMatching(row.operation.id)"
              >物料匹配</el-button>
              <el-button
                v-else
                link
                type="primary"
                size="small"
                data-action="view-matching"
                @click="openMaterialMatching(row.operation.id)"
              >查看匹配</el-button>
              <el-button
                v-if="canWrite && row.operation.status === 'draft'"
                link
                type="primary"
                size="small"
                data-action="publish"
                @click="onPublish(row.operation.id)"
              >发布</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > 0" class="table-footer">
        <span class="footer-total">共 {{ total }} 个版本</span>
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

    <el-dialog
      v-model="compareDialogVisible"
      title="方案对比"
      width="760px"
    >
      <VersionCompare :comparison="store.comparison" :can-read-prices="canReadPrices" />
      <template #footer>
        <el-button @click="compareDialogVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.quantity-version-page {
  gap: var(--spacing-section);
}

.filter-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.status-tabs {
  display: flex;
  gap: 0;
  border-bottom: 1px solid var(--color-border);
}

.status-tab {
  padding: 8px 16px;
  border: none;
  background: none;
  font-size: 13px;
  color: #6B7280;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: color 0.15s, border-color 0.15s;
}

.status-tab:hover {
  color: #374151;
}

.status-tab.active {
  color: #111827;
  border-bottom-color: #111827;
}

.tab-count {
  font-size: 11px;
  background: #F3F4F6;
  padding: 1px 6px;
  border-radius: 10px;
  color: #6B7280;
}

.status-tab.active .tab-count {
  background: #111827;
  color: #fff;
}

.filter-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.filter-divider {
  width: 1px;
  height: 20px;
  background: var(--color-border);
}

.filter-spacer {
  flex: 1;
}

.sel-info {
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
}

.sel-info b {
  color: var(--color-primary);
}

.table-error {
  margin-bottom: 12px;
}

.version-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.stack-cell {
  display: grid;
  gap: 4px;
  color: var(--color-text-secondary);
  line-height: 1.45;
}

.stack-cell small {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.match-progress {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 120px;
}

.match-progress-bar {
  height: 6px;
  border-radius: 3px;
  background: var(--color-border, #e5e7eb);
  overflow: hidden;
}

.match-progress-fill {
  display: block;
  height: 100%;
  border-radius: 3px;
  background: var(--color-primary, #2563eb);
  transition: width 0.2s ease;
}

.match-progress-text {
  color: var(--color-text-muted, #6b7280);
  font-size: var(--font-size-badge, 11px);
  line-height: 1.2;
}

.operation-actions {
  display: inline-flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
}

.operation-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.data-table :deep(.el-table__header-wrapper th .cell) {
  white-space: nowrap;
}

.compare-checkbox {
  margin-right: 0;
  height: auto;
}

.compare-checkbox :deep(.el-checkbox__label) {
  display: none;
}

:deep(.compare-col) {
  text-align: center;
}

:deep(.compare-col .cell) {
  padding: 0;
  overflow: visible;
  text-align: center;
}

.compare-checkbox :deep(.el-checkbox__input.is-checked .el-checkbox__inner),
.compare-checkbox :deep(.el-checkbox__input.is-indeterminate .el-checkbox__inner) {
  background-color: var(--color-primary, #2563eb);
  border-color: var(--color-primary, #2563eb);
}

.compare-checkbox :deep(.el-checkbox__inner) {
  border-color: var(--color-border-strong, #d1d5db);
}

.compare-checkbox :deep(.el-checkbox__inner:hover) {
  border-color: var(--color-primary, #2563eb);
}

.compare-checkbox :deep(.el-checkbox__input.is-checked + .el-checkbox__label) {
  color: var(--color-primary, #2563eb);
}
</style>
