<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import FaceTable from "./FaceTable.vue";
import MaterialSummary from "./MaterialSummary.vue";

const props = defineProps<{ sheetId: string }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value);
}

onMounted(() => void load());
watch(() => props.sheetId, () => void load());
</script>

<template>
  <div class="quantity-detail-page">
    <section v-if="store.currentSheet" class="content-panel">
      <div class="sheet-heading">
        <div>
          <p class="eyebrow">{{ store.currentSheet.project_code }}</p>
          <h2>{{ store.currentSheet.name }}</h2>
          <p class="muted">同步状态：{{ store.currentSheet.status }}</p>
        </div>
        <div class="heading-actions">
          <div v-if="canReadPrices" class="total">方案总价 <strong>{{ store.currentSheet.total_amount || "--" }}</strong></div>
        </div>
      </div>
      <div class="version-row">
        <span>模型版本：</span>
        <span v-for="version in store.currentSheet.model_versions" :key="version.id" class="version-tag">模型 V{{ version.version_no }}</span>
        <span>运营版本：</span>
        <span v-for="version in store.currentSheet.operation_versions" :key="version.id" class="version-tag">运营 V{{ version.version_no }}</span>
      </div>
    </section>
    <p v-else-if="store.detailLoading" class="muted">正在加载算量详情…</p>
    <p v-else-if="store.error" class="error">{{ store.error }}</p>

    <div v-if="store.currentSheet" class="summary-grid">
      <MaterialSummary :parts="store.currentSheet.parts" :can-read-prices="canReadPrices" />
      <FaceTable :faces="store.currentSheet.faces || []" :selected-component-id="null" />
    </div>
  </div>
</template>

<style scoped>
.quantity-detail-page { display: grid; gap: 10px; }
.sheet-heading, .version-row { display: flex; justify-content: space-between; align-items: center; gap: 14px; }
.heading-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 10px; }
h2, p { margin: 0; }
.eyebrow, .muted { color: var(--color-text-muted); }
.total { color: var(--color-text-secondary); text-align: right; }
.total strong { display: block; color: var(--color-text-primary); font-size: 22px; }
.version-row { justify-content: flex-start; flex-wrap: wrap; margin-top: 18px; }
.version-tag { padding: 4px 8px; border-radius: 4px; color: var(--color-primary); background: var(--color-primary-light); }
.summary-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.error { color: #dc2626; }
@media (max-width: 900px) { .sheet-heading { align-items: flex-start; flex-direction: column; } .heading-actions { align-items: flex-start; } .total { text-align: left; } .summary-grid { grid-template-columns: 1fr; } }
</style>
