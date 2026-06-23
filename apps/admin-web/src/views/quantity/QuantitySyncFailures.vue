<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import SyncFailurePanel from "./SyncFailurePanel.vue";

const props = defineProps<{ sheetId: string }>();
const router = useRouter();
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
    <div class="page-actions"><button @click="router.push('/supply/quantities')">返回列表</button><button @click="router.push(`/supply/quantities/${sheetId}`)">返回详情</button></div>
    <section v-if="store.currentSheet" class="content-panel"><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>同步异常 · {{ store.currentSheet.name }}</h2><p class="muted">查看 SU 算量插件同步失败原因，并重新处理可重试异常。</p></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载同步异常…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <SyncFailurePanel v-if="store.currentSheet" :failures="store.syncFailures" :can-retry="canRetry" @retry="retryFailure" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 18px; }.page-actions { display: flex; gap: 8px; }.page-actions button { padding: 8px 12px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; cursor: pointer; }.eyebrow, .muted { color: var(--color-text-muted); } h2, p { margin: 0; }.error { color: #dc2626; }
</style>
