<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import SyncFailurePanel from "./SyncFailurePanel.vue";

const props = defineProps<{ sheetId: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const canRetry = computed(() => identity.hasPermission("quantity:ingest"));

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value);
  await store.loadSupplementary(props.sheetId);
}

async function retryFailure(failureId: string) {
  await store.retryFailure(props.sheetId, failureId);
}

onMounted(() => void load());
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div class="quantity-operation-page">
    <section v-if="store.currentSheet" class="content-panel page-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>同步异常 · {{ store.currentSheet.name }}</h2><p class="muted">查看 SU 算量插件同步失败原因，并重新处理可重试异常。</p></div></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载同步异常…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <SyncFailurePanel v-if="store.currentSheet" :failures="store.syncFailures" :can-retry="canRetry" @retry="retryFailure" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 10px; }.page-heading, .heading-actions { display: flex; align-items: center; gap: 12px; }.page-heading { justify-content: space-between; }.heading-actions { justify-content: flex-end; flex-wrap: wrap; }.eyebrow, .muted { color: var(--color-text-muted); } h2, p { margin: 0; }.error { color: #dc2626; } @media (max-width: 900px) { .page-heading { align-items: flex-start; flex-direction: column; } }
</style>
