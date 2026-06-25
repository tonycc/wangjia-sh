<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { QuantityPart } from "../../quantity/quantity.types";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import ComponentTree from "./ComponentTree.vue";
import PartTable from "./PartTable.vue";
import SkuMappingDialog from "./SkuMappingDialog.vue";

const props = defineProps<{ sheetId: string; operationVersionId?: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const selectedComponentId = ref<string | null>(null);
const mappingPart = ref<QuantityPart | null>(null);
const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeOperation = computed(() => {
  const versions = store.currentSheet?.operation_versions || [];
  if (props.operationVersionId) {
    return versions.find((version) => version.id === props.operationVersionId) || null;
  }
  return versions[0] || null;
});
const canEdit = computed(() => canWrite.value && activeOperation.value?.status === "draft");
const filteredParts = computed(() => store.currentSheet?.parts.filter((part) => !selectedComponentId.value || part.component_id === selectedComponentId.value) || []);

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value, props.operationVersionId);
  await store.loadSupplementary(props.sheetId);
}

async function savePart(part: QuantityPart, input: { quantity?: string; notes?: string }) {
  if (!activeOperation.value) return;
  await store.savePart(props.sheetId, activeOperation.value.id, part.id, input, canReadPrices.value);
}

async function mapSku(skuId: string) {
  if (!mappingPart.value || !activeOperation.value) return;
  await store.savePart(props.sheetId, activeOperation.value.id, mappingPart.value.id, { sku_id: skuId }, canReadPrices.value);
  mappingPart.value = null;
}

onMounted(() => void load());
watch(() => [props.sheetId, props.operationVersionId], () => void load());
</script>

<template>
  <div class="quantity-operation-page">
    <section v-if="store.currentSheet" class="content-panel page-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>物料匹配 · {{ store.currentSheet.name }}</h2><p class="muted">在指定运营版本中维护组件部品与材料库 SKU 的映射。</p></div><div v-if="activeOperation" class="version-badge">运营 V{{ activeOperation.version_no }} · {{ activeOperation.status }}</div></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载物料匹配数据…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <section v-if="store.currentSheet" class="detail-grid"><div class="content-panel"><h3>组件树</h3><ComponentTree :parts="store.currentSheet.parts" :selected-component-id="selectedComponentId" @select="selectedComponentId = $event" /></div><div class="content-panel"><div class="panel-heading"><div><h3>部品清单</h3><p>数量、备注与物料匹配保存到当前运营版本。</p><p v-if="activeOperation && activeOperation.status !== 'draft'" class="muted">该运营版本已发布，仅可查看；请复制新版本后继续匹配。</p></div><span>{{ filteredParts.length }} 个部品</span></div><PartTable :parts="filteredParts" :can-write="canEdit" :can-read-prices="canReadPrices" @map="mappingPart = $event" @save="savePart" /></div></section>
    <SkuMappingDialog :visible="Boolean(mappingPart)" :part="mappingPart" @close="mappingPart = null" @select="mapSku" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 10px; }.page-heading, .heading-actions { display: flex; align-items: center; gap: 12px; }.page-heading { justify-content: space-between; }.heading-actions { justify-content: flex-end; flex-wrap: wrap; }.eyebrow, .muted, .panel-heading p { color: var(--color-text-muted); } h2, h3, p { margin: 0; }.version-badge { padding: 5px 9px; border-radius: var(--radius-tag); color: var(--color-primary); background: var(--color-primary-light); font-size: var(--font-size-caption); font-weight: var(--font-weight-title); white-space: nowrap; }.detail-grid { display: grid; grid-template-columns: minmax(180px, 24%) 1fr; gap: 12px; }.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 14px; }.error { color: #dc2626; } @media (max-width: 900px) { .page-heading { align-items: flex-start; flex-direction: column; } .detail-grid { grid-template-columns: 1fr; } }
</style>
