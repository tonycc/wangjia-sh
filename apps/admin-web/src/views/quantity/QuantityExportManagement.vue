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
const activeOperation = computed(() => store.currentSheet?.operation_versions[0] || null);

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
  <div class="quantity-operation-page">
    <section v-if="store.currentSheet" class="content-panel page-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>导出管理 · {{ store.currentSheet.name }}</h2><p class="muted">创建工程清单、部品清单或材料表导出文件。</p></div><div class="heading-actions"><button class="secondary-action" @click="router.push(`/supply/quantities/${props.sheetId}`)">返回详情</button><button v-if="canExport" class="primary-action" @click="exportDialogVisible = true">创建导出</button></div></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载导出记录…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <section v-if="store.currentSheet" class="content-panel"><h3>导出记录</h3><ul class="export-list"><li v-for="item in store.exports" :key="item.id"><span>{{ item.format.toUpperCase() }} · {{ item.include_prices ? "含价" : "不含价" }}</span><span>{{ item.status }}</span></li><li v-if="store.exports.length === 0" class="muted">暂无导出记录</li></ul></section>
    <ExportDialog :visible="exportDialogVisible" :operation-version-id="activeOperation?.id || null" :can-include-prices="canReadPrices" :exports="store.exports" @close="exportDialogVisible = false" @request="requestExport" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 10px; }.page-heading, .heading-actions { display: flex; align-items: center; gap: 12px; }.page-heading { justify-content: space-between; }.heading-actions { justify-content: flex-end; flex-wrap: wrap; }.primary-action, .secondary-action { padding: 8px 12px; border-radius: 6px; cursor: pointer; }.primary-action { border: 1px solid var(--color-primary); color: #fff; background: var(--color-primary); }.secondary-action { border: 1px solid var(--color-border); color: var(--color-text-primary); background: #fff; }.eyebrow, .muted { color: var(--color-text-muted); } h2, h3, p { margin: 0; }.export-list { margin: 14px 0 0; padding: 0; list-style: none; }.export-list li { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--color-border); }.error { color: #dc2626; } @media (max-width: 900px) { .page-heading { align-items: start; flex-direction: column; } }
</style>
