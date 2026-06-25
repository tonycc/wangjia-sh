<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import VersionCompare from "./VersionCompare.vue";

const props = defineProps<{ sheetId: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const leftOperationId = ref("");
const rightOperationId = ref("");
const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeOperation = computed(() => store.currentSheet?.operation_versions[0] || null);
const versionRows = computed(() => {
  const sheet = store.currentSheet;
  if (!sheet) return [];
  return sheet.operation_versions.map((operation, index) => {
    const model = sheet.model_versions.find((item) => item.id === operation.model_version_id);
    return {
      operation,
      model,
      isLatest: index === 0,
    };
  });
});

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value);
  const versions = store.currentSheet?.operation_versions || [];
  leftOperationId.value = versions[1]?.id || versions[0]?.id || "";
  rightOperationId.value = versions[0]?.id || "";
}

async function duplicateVersion() {
  if (!activeOperation.value) return;
  await store.createOperationVersion(props.sheetId, { model_version_id: activeOperation.value.model_version_id, source_operation_version_id: activeOperation.value.id }, canReadPrices.value);
  await load();
}

async function compareVersions() {
  if (leftOperationId.value && rightOperationId.value) await store.loadComparison(props.sheetId, leftOperationId.value, rightOperationId.value);
}

function openDetail(operationVersionId: string) {
  void router.push({
    path: `/supply/quantities/${props.sheetId}`,
    query: { operationVersionId },
  });
}

function openMaterialMatching(operationVersionId: string) {
  void router.push({
    path: `/supply/quantities/${props.sheetId}/material-matching`,
    query: { operationVersionId },
  });
}

onMounted(() => void load());
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div class="quantity-operation-page">
    <section v-if="store.currentSheet" class="content-panel page-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>版本管理 · {{ store.currentSheet.name }}</h2><p class="muted">管理运营版本并对比模型数据和材料变更。</p></div><div class="heading-actions"><button v-if="canWrite && activeOperation" class="primary-action" @click="duplicateVersion">复制运营版本</button></div></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载运营版本…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <section v-if="store.currentSheet" class="content-panel version-list-panel"><div class="panel-heading"><div><h3>版本列表</h3><p class="muted">从指定运营版本进入详情或物料匹配，避免默认使用最新版本。</p></div><span>{{ versionRows.length }} 个运营版本</span></div><table class="version-table"><thead><tr><th>运营版本</th><th>状态</th><th>模型版本</th><th>模型来源</th><th>操作</th></tr></thead><tbody><tr v-for="row in versionRows" :key="row.operation.id"><td><strong>运营 V{{ row.operation.version_no }}</strong><span v-if="row.isLatest" class="version-tag">当前</span></td><td>{{ row.operation.status }}</td><td>模型 V{{ row.model?.version_no ?? "--" }}</td><td><span>{{ row.model?.source_version ?? "--" }}</span><small>{{ row.model?.model_key ?? "--" }}</small></td><td><div class="row-actions"><button @click="openDetail(row.operation.id)">详情</button><button :disabled="row.operation.status !== 'draft'" @click="openMaterialMatching(row.operation.id)">物料匹配</button></div></td></tr><tr v-if="versionRows.length === 0"><td colspan="5" class="empty">暂无运营版本</td></tr></tbody></table></section>
    <section v-if="store.currentSheet" class="content-panel compare-panel"><div><h3>运营版本对比</h3><p class="muted">选择两个运营版本比较模型数据与材料变更。</p></div><div class="compare-controls"><select v-model="leftOperationId"><option v-for="version in store.currentSheet.operation_versions" :key="version.id" :value="version.id">运营 V{{ version.version_no }}</option></select><span>对比</span><select v-model="rightOperationId"><option v-for="version in store.currentSheet.operation_versions" :key="version.id" :value="version.id">运营 V{{ version.version_no }}</option></select><button @click="compareVersions">查看差异</button></div></section>
    <VersionCompare v-if="store.currentSheet" :comparison="store.comparison" :can-read-prices="canReadPrices" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 10px; }.page-heading, .heading-actions, .compare-panel, .compare-controls { display: flex; align-items: center; gap: 12px; }.page-heading, .compare-panel { justify-content: space-between; }.heading-actions { justify-content: flex-end; flex-wrap: wrap; }.compare-controls button, select, .row-actions button { padding: 8px 12px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; cursor: pointer; }.row-actions button:disabled { color: var(--color-text-muted); cursor: not-allowed; background: var(--color-bg-subtle); }.eyebrow, .muted { color: var(--color-text-muted); } h2, h3, p { margin: 0; }.version-list-panel { padding: 0; overflow: hidden; }.version-list-panel .panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0; padding: 14px 16px; border-bottom: 1px solid var(--color-border); }.version-table { width: 100%; border-collapse: collapse; }.version-table th, .version-table td { padding: 11px 16px; border-bottom: 1px solid var(--color-border); text-align: left; }.version-table th { color: var(--color-text-secondary); font-size: var(--font-size-caption); font-weight: var(--font-weight-title); background: var(--color-bg-page); }.version-table strong { color: var(--color-text-heading); }.version-tag { display: inline-flex; margin-left: 8px; padding: 2px 7px; border-radius: var(--radius-tag); color: var(--color-primary); background: var(--color-primary-light); font-size: var(--font-size-caption); }.version-table small { display: block; margin-top: 2px; color: var(--color-text-muted); }.row-actions { display: flex; gap: 8px; }.empty { color: var(--color-text-muted); text-align: center !important; }.primary-action { padding: 8px 12px; border: 1px solid var(--color-primary); border-radius: 6px; color: #fff; background: var(--color-primary) !important; cursor: pointer; }.error { color: #dc2626; } @media (max-width: 900px) { .page-heading, .compare-panel, .version-list-panel .panel-heading { align-items: start; flex-direction: column; } .heading-actions, .compare-controls, .row-actions { flex-wrap: wrap; } }
</style>
