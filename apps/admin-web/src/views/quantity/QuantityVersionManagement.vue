<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import VersionCompare from "./VersionCompare.vue";

const props = defineProps<{ sheetId: string }>();
const router = useRouter();
const store = useQuantityStore();
const identity = useIdentityStore();
const leftOperationId = ref("");
const rightOperationId = ref("");
const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeOperation = computed(() => store.currentSheet?.operation_versions[0] || null);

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

onMounted(() => void load());
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div class="quantity-operation-page">
    <div class="page-actions"><button @click="router.push('/supply/quantities')">返回列表</button><button @click="router.push(`/supply/quantities/${sheetId}`)">返回详情</button></div>
    <section v-if="store.currentSheet" class="content-panel page-heading"><div><p class="eyebrow">{{ store.currentSheet.project_code }}</p><h2>版本管理 · {{ store.currentSheet.name }}</h2><p class="muted">管理运营版本并对比模型数据和材料变更。</p></div><button v-if="canWrite && activeOperation" class="primary-action" @click="duplicateVersion">复制运营版本</button></section>
    <p v-else-if="store.detailLoading" class="muted">正在加载运营版本…</p><p v-else-if="store.error" class="error">{{ store.error }}</p>
    <section v-if="store.currentSheet" class="content-panel compare-panel"><div><h3>运营版本对比</h3><p class="muted">选择两个运营版本比较模型数据与材料变更。</p></div><div class="compare-controls"><select v-model="leftOperationId"><option v-for="version in store.currentSheet.operation_versions" :key="version.id" :value="version.id">运营 V{{ version.version_no }}</option></select><span>对比</span><select v-model="rightOperationId"><option v-for="version in store.currentSheet.operation_versions" :key="version.id" :value="version.id">运营 V{{ version.version_no }}</option></select><button @click="compareVersions">查看差异</button></div></section>
    <VersionCompare v-if="store.currentSheet" :comparison="store.comparison" :can-read-prices="canReadPrices" />
  </div>
</template>

<style scoped>
.quantity-operation-page { display: grid; gap: 18px; }.page-actions, .page-heading, .compare-panel, .compare-controls { display: flex; align-items: center; gap: 12px; }.page-heading, .compare-panel { justify-content: space-between; }.page-actions button, .compare-controls button, select { padding: 8px 12px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; cursor: pointer; }.eyebrow, .muted { color: var(--color-text-muted); } h2, h3, p { margin: 0; }.primary-action { color: #fff; border-color: var(--color-primary); background: var(--color-primary) !important; }.error { color: #dc2626; } @media (max-width: 900px) { .page-heading, .compare-panel { align-items: start; flex-direction: column; } .compare-controls { flex-wrap: wrap; } }
</style>
