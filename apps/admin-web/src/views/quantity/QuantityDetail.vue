<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import type { QuantityPart } from "../../quantity/quantity.types";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import ComponentTree from "./ComponentTree.vue";
import ExportDialog from "./ExportDialog.vue";
import FaceTable from "./FaceTable.vue";
import MaterialSummary from "./MaterialSummary.vue";
import PartTable from "./PartTable.vue";
import SkuMappingDialog from "./SkuMappingDialog.vue";
import SyncFailurePanel from "./SyncFailurePanel.vue";
import VersionCompare from "./VersionCompare.vue";

const props = defineProps<{ sheetId: string }>();
const router = useRouter();
const store = useQuantityStore();
const identity = useIdentityStore();
const selectedComponentId = ref<string | null>(null);
const mappingPart = ref<QuantityPart | null>(null);
const exportDialogVisible = ref(false);
const leftOperationId = ref("");
const rightOperationId = ref("");
const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const canExport = computed(() => identity.hasPermission("quantity:export"));
const canRetry = computed(() => identity.hasPermission("quantity:ingest"));
const activeOperation = computed(() => store.currentSheet?.operation_versions[0] || null);
const filteredParts = computed(() => store.currentSheet?.parts.filter((part) => !selectedComponentId.value || part.component_id === selectedComponentId.value) || []);

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value);
  await store.loadSupplementary(props.sheetId);
  const versions = store.currentSheet?.operation_versions || [];
  leftOperationId.value = versions[1]?.id || versions[0]?.id || "";
  rightOperationId.value = versions[0]?.id || "";
}
onMounted(() => void load());
watch(() => props.sheetId, () => void load());

async function savePart(part: QuantityPart, input: { quantity?: string; notes?: string }) {
  if (!activeOperation.value) return;
  await store.savePart(props.sheetId, activeOperation.value.id, part.id, input, canReadPrices.value);
}

async function mapSku(skuId: string) {
  if (!mappingPart.value || !activeOperation.value) return;
  await store.savePart(props.sheetId, activeOperation.value.id, mappingPart.value.id, { sku_id: skuId }, canReadPrices.value);
  mappingPart.value = null;
}

async function duplicateVersion() {
  if (!activeOperation.value) return;
  await store.createOperationVersion(props.sheetId, { model_version_id: activeOperation.value.model_version_id, source_operation_version_id: activeOperation.value.id }, canReadPrices.value);
}

async function compareVersions() {
  if (leftOperationId.value && rightOperationId.value) {
    await store.loadComparison(props.sheetId, leftOperationId.value, rightOperationId.value);
  }
}

async function retryFailure(failureId: string) { await store.retryFailure(props.sheetId, failureId); }

async function requestExport(input: { operation_version_id: string; format: string; template: string; include_prices: boolean }) {
  await store.requestExport(props.sheetId, input);
  exportDialogVisible.value = false;
}
</script>

<template>
  <div class="quantity-detail-page">
    <div class="page-actions"><button @click="router.push('/supply/quantities')">返回列表</button><div><button v-if="canExport" @click="exportDialogVisible = true">导出</button><button v-if="canWrite && activeOperation" class="primary-action" @click="duplicateVersion">复制运营版本</button></div></div>
    <section v-if="store.currentSheet" class="content-panel"><div class="sheet-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>{{ store.currentSheet.name }}</h2><p class="muted">同步状态：{{ store.currentSheet.status }}</p></div><div v-if="canReadPrices" class="total">方案总价 <strong>{{ store.currentSheet.total_amount || "--" }}</strong></div></div>
      <div class="version-row"><span>模型版本：</span><button v-for="version in store.currentSheet.model_versions" :key="version.id" class="version-tag">模型 V{{ version.version_no }}</button><span>运营版本：</span><button v-for="version in store.currentSheet.operation_versions" :key="version.id" class="version-tag">运营 V{{ version.version_no }}</button></div>
    </section>
    <p v-else-if="store.detailLoading" class="muted">正在加载算量详情…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <section v-if="store.currentSheet" class="detail-grid"><div class="content-panel"><h3>组件树</h3><ComponentTree :parts="store.currentSheet.parts" :selected-component-id="selectedComponentId" @select="selectedComponentId = $event" /></div><div class="content-panel"><div class="panel-heading"><div><h3>部品清单</h3><p>数量、备注与物料匹配保存到当前运营版本。</p></div><span>{{ filteredParts.length }} 个部品</span></div><PartTable :parts="filteredParts" :can-write="canWrite" :can-read-prices="canReadPrices" @map="mappingPart = $event" @save="savePart" /></div></section>
    <div v-if="store.currentSheet" class="summary-grid"><MaterialSummary :parts="store.currentSheet.parts" :can-read-prices="canReadPrices" /><FaceTable :faces="store.currentSheet.faces || []" :selected-component-id="selectedComponentId" /></div>
    <section v-if="store.currentSheet" class="content-panel compare-panel"><div><h3>版本对比</h3><p class="muted">选择两个运营版本比较模型数据与材料变更。</p></div><div class="compare-controls"><select v-model="leftOperationId"><option v-for="version in store.currentSheet.operation_versions" :key="version.id" :value="version.id">运营 V{{ version.version_no }}</option></select><span>对比</span><select v-model="rightOperationId"><option v-for="version in store.currentSheet.operation_versions" :key="version.id" :value="version.id">运营 V{{ version.version_no }}</option></select><button @click="compareVersions">查看差异</button></div></section>
    <VersionCompare v-if="store.currentSheet" :comparison="store.comparison" :can-read-prices="canReadPrices" />
    <SyncFailurePanel :failures="store.syncFailures" :can-retry="canRetry" @retry="retryFailure" />
    <SkuMappingDialog :visible="Boolean(mappingPart)" :part="mappingPart" @close="mappingPart = null" @select="mapSku" />
    <ExportDialog :visible="exportDialogVisible" :operation-version-id="activeOperation?.id || null" :can-include-prices="canReadPrices" :exports="store.exports" @close="exportDialogVisible = false" @request="requestExport" />
  </div>
</template>

<style scoped>
.quantity-detail-page { display: grid; gap: 18px; } .page-actions, .page-actions > div { display: flex; justify-content: space-between; gap: 8px; } button, select { padding: 8px 12px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; cursor: pointer; } .sheet-heading, .version-row, .panel-heading { display: flex; justify-content: space-between; align-items: center; gap: 14px; } h2, h3, p { margin: 0; } .eyebrow, .muted, .panel-heading p { color: var(--color-text-muted); } .total { color: var(--color-text-secondary); } .total strong { display: block; color: var(--color-text-primary); font-size: 22px; } .version-row { justify-content: flex-start; flex-wrap: wrap; margin-top: 18px; } .version-tag { padding: 4px 8px; color: var(--color-primary); background: var(--color-primary-light); border: 0; } .detail-grid, .summary-grid { display: grid; grid-template-columns: minmax(180px, 24%) 1fr; gap: 18px; } .summary-grid { grid-template-columns: 1fr 1fr; } .panel-heading { margin-bottom: 14px; } .compare-panel, .compare-controls { display: flex; align-items: center; justify-content: space-between; gap: 12px; } .error { color: #dc2626; } @media (max-width: 900px) { .detail-grid, .summary-grid { grid-template-columns: 1fr; } .compare-panel { align-items: start; flex-direction: column; } }
</style>
