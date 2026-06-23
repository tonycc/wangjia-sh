<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import type { QuantityPart } from "../../quantity/quantity.types";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import ComponentTree from "./ComponentTree.vue";
import PartTable from "./PartTable.vue";
import SkuMappingDialog from "./SkuMappingDialog.vue";

const props = defineProps<{ sheetId: string }>();
const router = useRouter();
const store = useQuantityStore();
const identity = useIdentityStore();
const selectedComponentId = ref<string | null>(null);
const mappingPart = ref<QuantityPart | null>(null);
const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeOperation = computed(() => store.currentSheet?.operation_versions[0] || null);
const filteredParts = computed(() => store.currentSheet?.parts.filter((part) => !selectedComponentId.value || part.component_id === selectedComponentId.value) || []);

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value);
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
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div class="quantity-operation-page">
    <div class="page-actions"><button @click="router.push('/supply/quantities')">返回列表</button><button @click="router.push(`/supply/quantities/${sheetId}`)">返回详情</button></div>
    <section v-if="store.currentSheet" class="content-panel page-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>物料匹配 · {{ store.currentSheet.name }}</h2><p class="muted">在当前运营版本中维护组件部品与材料库 SKU 的映射。</p></div></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载物料匹配数据…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <section v-if="store.currentSheet" class="detail-grid"><div class="content-panel"><h3>组件树</h3><ComponentTree :parts="store.currentSheet.parts" :selected-component-id="selectedComponentId" @select="selectedComponentId = $event" /></div><div class="content-panel"><div class="panel-heading"><div><h3>部品清单</h3><p>数量、备注与物料匹配保存到当前运营版本。</p></div><span>{{ filteredParts.length }} 个部品</span></div><PartTable :parts="filteredParts" :can-write="canWrite" :can-read-prices="canReadPrices" @map="mappingPart = $event" @save="savePart" /></div></section>
    <SkuMappingDialog :visible="Boolean(mappingPart)" :part="mappingPart" @close="mappingPart = null" @select="mapSku" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 18px; }.page-actions { display: flex; gap: 8px; }.page-actions button { padding: 8px 12px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; cursor: pointer; }.eyebrow, .muted, .panel-heading p { color: var(--color-text-muted); } h2, h3, p { margin: 0; }.detail-grid { display: grid; grid-template-columns: minmax(180px, 24%) 1fr; gap: 18px; }.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 14px; }.error { color: #dc2626; } @media (max-width: 900px) { .detail-grid { grid-template-columns: 1fr; } }
</style>
