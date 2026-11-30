<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { QuantityPart } from "../../quantity/quantity.types";
import { useIdentityStore } from "../../stores/identity";
import { useMaterialStore } from "../../stores/material";
import { useQuantityStore } from "../../stores/quantity";
import ComponentTree from "./ComponentTree.vue";
import PartTable from "./PartTable.vue";

const props = defineProps<{ sheetId: string; operationVersionId?: string }>();
const store = useQuantityStore();
const materialStore = useMaterialStore();
const identity = useIdentityStore();
const selectedComponentId = ref<string | null>(null);
const canWrite = computed(() => identity.hasPermission("quantity:write"));
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));
const activeSheet = computed(() =>
  store.currentSheet?.id === props.sheetId ? store.currentSheet : null,
);
const activeOperation = computed(() => {
  const versions = activeSheet.value?.operation_versions || [];
  if (props.operationVersionId) {
    return versions.find((version) => version.id === props.operationVersionId) || null;
  }
  return versions[0] || null;
});
const canEdit = computed(() => canWrite.value && activeOperation.value?.status === "draft");
const filteredParts = computed(() => activeSheet.value?.parts.filter((part) => !selectedComponentId.value || part.component_id === selectedComponentId.value) || []);

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value, props.operationVersionId);
  await store.loadSupplementary(props.sheetId);
  await Promise.all([materialStore.loadCategories(), materialStore.loadBrands()]);
}

async function savePart(part: QuantityPart, input: { quantity?: string; notes?: string }) {
  if (!activeOperation.value) return;
  await store.savePart(props.sheetId, activeOperation.value.id, part.id, input, canReadPrices.value);
}

async function mapSku(part: QuantityPart, skuId: string | null) {
  if (!activeOperation.value) return;
  await store.savePart(props.sheetId, activeOperation.value.id, part.id, { sku_id: skuId }, canReadPrices.value);
}

onMounted(() => void load());
watch(() => [props.sheetId, props.operationVersionId], () => void load());
</script>

<template>
  <div v-loading="store.detailLoading" class="ops-page quantity-matching-page">
    <el-alert
      v-if="store.error && !activeSheet"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />
    <section v-if="activeSheet" class="detail-grid">
      <div class="content-panel tree-panel">
        <h3>组件树</h3>
        <ComponentTree :parts="activeSheet.parts" :selected-component-id="selectedComponentId" @select="selectedComponentId = $event" />
      </div>
      <div class="content-panel">
        <div class="panel-heading">
          <div>
            <h3>部品清单</h3>
            <p>数量、备注与物料匹配保存到当前运营版本。</p>
            <p v-if="activeOperation && activeOperation.status !== 'draft'" class="muted">该运营版本已发布，仅可查看；请复制新版本后继续匹配。</p>
          </div>
          <span>{{ filteredParts.length }} 个部品</span>
        </div>
        <PartTable
          :parts="filteredParts"
          :can-write="canEdit"
          :can-read-prices="canReadPrices"
          @map="mapSku"
          @save="savePart"
        />
      </div>
    </section>
  </div>
</template>

<style scoped>
.quantity-matching-page {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-section, 14px);
}

.muted,
.panel-heading p {
  color: var(--color-text-muted);
}

h3,
p {
  margin: 0;
}

.detail-grid {
  display: grid;
  grid-template-columns: minmax(180px, 24%) 1fr;
  gap: 12px;
}

.tree-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.panel-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 14px;
}

@media (max-width: 900px) {
  .detail-grid {
    grid-template-columns: 1fr;
  }
}
</style>
