<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import ExportDialog from "./ExportDialog.vue";

const props = defineProps<{ sheetId: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const exportDialogVisible = ref(false);
const canExport = computed(() => identity.hasPermission("quantity:export"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeSheet = computed(() =>
  store.currentSheet?.id === props.sheetId ? store.currentSheet : null,
);
const activeOperation = computed(() => activeSheet.value?.operation_versions[0] || null);

function exportStatusTag(status: string): { type: "success" | "warning" | "danger" | "info"; label: string } {
  if (status === "completed") return { type: "success", label: "已完成" };
  if (status === "failed") return { type: "danger", label: "失败" };
  if (status === "pending" || status === "processing") return { type: "warning", label: "生成中" };
  return { type: "info", label: status };
}

function goDetail() {
  void router.push(`/supply/quantities/${encodeURIComponent(props.sheetId)}`);
}

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value);
  await store.loadSupplementary(props.sheetId);
}

async function requestExport(input: { operation_version_id: string; format: string; template: string; include_prices: boolean }) {
  await store.requestExport(props.sheetId, input);
  exportDialogVisible.value = false;
}

onMounted(() => void load());
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div v-loading="store.detailLoading" class="ops-page quantity-operation-page">
    <el-alert
      v-if="store.error && !activeSheet"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />

    <section v-if="activeSheet" class="content-panel page-heading">
      <div>
        <p class="eyebrow">{{ activeSheet.project_code }}</p>
        <h2>导出管理 · {{ activeSheet.name }}</h2>
        <p class="muted">创建工程清单、部品清单或材料表导出文件。</p>
      </div>
      <div class="heading-actions">
        <el-button @click="goDetail">返回详情</el-button>
        <el-button v-if="canExport" type="primary" @click="exportDialogVisible = true">创建导出</el-button>
      </div>
    </section>

    <section v-if="activeSheet" class="content-panel">
      <h3>导出记录</h3>
      <ul class="export-list">
        <li v-for="item in store.exports" :key="item.id">
          <span>{{ item.format.toUpperCase() }} · {{ item.include_prices ? "含价" : "不含价" }}</span>
          <el-tag size="small" :type="exportStatusTag(item.status).type" disable-transitions>
            {{ exportStatusTag(item.status).label }}
          </el-tag>
        </li>
        <li v-if="store.exports.length === 0" class="muted">暂无导出记录</li>
      </ul>
    </section>

    <ExportDialog
      :visible="exportDialogVisible"
      :operation-version-id="activeOperation?.id || null"
      :can-include-prices="canReadPrices"
      :exports="store.exports"
      @close="exportDialogVisible = false"
      @request="requestExport"
    />
  </div>
</template>

<style scoped>
.quantity-operation-page {
  display: grid;
  gap: 10px;
}

.page-heading,
.heading-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.page-heading {
  justify-content: space-between;
}

.heading-actions {
  justify-content: flex-end;
  flex-wrap: wrap;
}

.eyebrow,
.muted {
  color: var(--color-text-muted);
}

h2,
h3,
p {
  margin: 0;
}

.export-list {
  margin: 14px 0 0;
  padding: 0;
  list-style: none;
}

.export-list li {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px solid var(--color-border);
}

@media (max-width: 900px) {
  .page-heading {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
