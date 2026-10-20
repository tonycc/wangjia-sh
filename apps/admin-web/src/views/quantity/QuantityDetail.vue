<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantityPart } from "../../quantity/quantity.types";

const props = defineProps<{ sheetId: string; operationVersionId?: string; embedded?: boolean }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const canReadPrices = computed(() => identity.hasPermission("quantity:price:read"));

const embeddedVersionId = ref<string>();
const requestedVersionId = computed(() => props.embedded ? embeddedVersionId.value : props.operationVersionId);
const operationVersions = computed(() => store.currentSheet?.operation_versions ?? []);
// 当前展示的运营版本：优先取路由传入的 operationVersionId，缺省时回退到第一个版本。
const activeVersionId = computed(() => requestedVersionId.value ?? operationVersions.value[0]?.id);

const versionGroups = computed(() => (store.currentSheet?.model_versions ?? []).map((model) => ({
  model,
  operations: operationVersions.value.filter((operation) => operation.model_version_id === model.id)
    .sort((a, b) => b.version_no - a.version_no),
})).sort((a, b) => b.model.version_no - a.model.version_no));

function selectVersion(versionId: string) {
  if (versionId === activeVersionId.value) return;
  if (props.embedded) {
    embeddedVersionId.value = versionId;
    return;
  }
  // 通过路由 query 切换运营版本，触发 watch 重新加载对应版本明细。
  router.replace({
    query: { ...router.currentRoute.value.query, operationVersionId: versionId },
  });
}

function versionStatusLabel(status: string): string {
  return status === "draft" ? "草稿" : "已发布";
}

const parts = computed(() => store.currentSheet?.parts ?? []);
const componentKeyword = ref("");
const productKeyword = ref("");
const unmatchedOnly = ref(false);
function hasMatchedProduct(part: QuantityPart) {
  return Boolean(part.project_product_id || part.mapped_sku_id);
}
function matchedProductName(part: QuantityPart) {
  if (part.project_product_id) return part.product_name || "已关联项目产品";
  if (part.mapped_sku_id) return part.mapped_sku_name || "已匹配 SKU";
  return "未匹配产品";
}
function productSearchValues(part: QuantityPart) {
  return [
    matchedProductName(part),
    ...(part.project_product_id ? [part.project_product_code, part.catalog_code] : []),
    part.mapped_sku_id ? part.mapped_sku_name : null,
  ];
}
const filteredParts = computed(() => {
  const component = componentKeyword.value.trim().toLocaleLowerCase();
  const product = productKeyword.value.trim().toLocaleLowerCase();
  return parts.value.filter((part) =>
    (!component || (part.component_name || `组件 ${part.component_id}`).toLocaleLowerCase().includes(component))
    && (!product || productSearchValues(part).some((value) => value?.toLocaleLowerCase().includes(product)))
    && (!unmatchedOnly.value || !hasMatchedProduct(part)),
  );
});
function resetFilters() {
  componentKeyword.value = "";
  productKeyword.value = "";
  unmatchedOnly.value = false;
}
watch(() => [props.sheetId, requestedVersionId.value], resetFilters);
const componentCount = computed(() => new Set(parts.value.map((part) => part.component_id)).size);
const totalRows = computed(() => parts.value.length);
const totalLabel = computed(() => {
  if (!parts.value.length || parts.value.every((part) => part.subtotal == null)) return "待计价";
  if (parts.value.some((part) => part.subtotal == null)) return "部分计价";
  return store.currentSheet?.total_amount ?? "待计价";
});

// 每条明细保留来源单位，不把米和毫米等不同口径直接相加。
function displayUnit(unit: string) {
  return ({ m2: "㎡", "m²": "㎡", m3: "m³" } as Record<string, string>)[unit] ?? unit;
}
function displayQuantity(part: QuantityPart) {
  return part.quantity == null || part.quantity === "" ? "—" : part.quantity;
}

async function load() {
  await store.loadDetail(props.sheetId, canReadPrices.value, requestedVersionId.value);
}

onMounted(() => void load());
watch(() => [props.sheetId, requestedVersionId.value], () => void load());
</script>

<template>
  <div class="quantity-detail-page" :class="{ embedded: props.embedded }">
    <section v-if="store.currentSheet && !store.detailLoading" class="content-panel">
      <div v-if="!embedded" class="sheet-heading">
        <div>
          <p class="eyebrow">{{ store.currentSheet.project_code }}</p>
          <h2>{{ store.currentSheet.name }}</h2>
          <p class="muted">同步状态：{{ store.currentSheet.status }}</p>
        </div>
        <div class="heading-actions">
          <div v-if="canReadPrices" class="total">方案总价 <strong>{{ totalLabel }}</strong></div>
        </div>
      </div>
      <div class="version-selector">
        <label for="quantity-version">查看版本</label>
        <el-select
          id="quantity-version"
          :model-value="activeVersionId"
          class="version-select"
          placeholder="暂无运营版本"
          :disabled="operationVersions.length === 0"
          data-action="version-select"
          @update:model-value="selectVersion"
        >
          <el-option-group v-for="group in versionGroups" :key="group.model.id" :label="`模型 V${group.model.version_no}`">
            <el-option
              v-for="version in group.operations"
              :key="version.id"
              :value="version.id"
              :label="`模型 V${group.model.version_no} · 运营 V${version.version_no}（${versionStatusLabel(version.status)}）`"
            />
          </el-option-group>
        </el-select>
        <span v-if="!embedded" class="version-hint">运营版本在各模型下独立编号</span>
        <template v-if="embedded">
          <span class="detail-count">{{ componentCount }} 个组件 · {{ totalRows }} 条明细</span>
          <span v-if="canReadPrices" class="inline-total">方案总价 <strong>{{ totalLabel }}</strong></span>
        </template>
      </div>
    </section>
    <p v-else-if="store.detailLoading" class="muted">正在加载算量详情…</p>
    <p v-else-if="store.error" class="error">{{ store.error }}</p>

    <section v-if="store.currentSheet && !store.detailLoading" class="content-panel quantity-component-panel">
      <div v-if="!embedded" class="panel-heading">
        <div>
          <h3>算量明细</h3>
          <p class="muted">按来源单位展示各组件的算量明细。</p>
        </div>
        <span class="detail-count">{{ componentCount }} 个组件 · {{ totalRows }} 条明细</span>
      </div>

      <div class="detail-filters">
        <el-input v-model="componentKeyword" placeholder="搜索组件名称" aria-label="搜索组件名称" clearable />
        <el-input v-model="productKeyword" placeholder="搜索匹配产品" aria-label="搜索匹配产品" clearable />
        <el-checkbox v-model="unmatchedOnly">仅未匹配产品</el-checkbox>
        <el-button @click="resetFilters">重置</el-button>
        <span class="detail-count">显示 {{ filteredParts.length }} / {{ totalRows }} 条</span>
      </div>
      <el-table :data="filteredParts" row-key="id" class="data-table quantity-component-table"
        :empty-text="parts.length ? '没有符合筛选条件的明细' : '暂无组件算量明细'">
        <el-table-column label="组件名称" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.component_name || `组件 ${row.component_id}` }}</template>
        </el-table-column>
        <el-table-column label="算量项" min-width="160">
          <template #default="{ row }">
            {{ row.name }}
            <small v-if="row.material_tag && row.material_tag !== row.name">{{ row.material_tag }}</small>
          </template>
        </el-table-column>
        <el-table-column label="数量" min-width="120" align="right">
          <template #default="{ row }">{{ displayQuantity(row) }}</template>
        </el-table-column>
        <el-table-column label="单位" width="100">
          <template #default="{ row }">{{ displayUnit(row.unit) }}</template>
        </el-table-column>
        <el-table-column label="匹配产品" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            {{ matchedProductName(row) }}
            <template v-if="row.project_product_id">
              <small v-if="row.project_product_code">项目产品编码：{{ row.project_product_code }}</small>
              <small v-if="row.catalog_code && row.catalog_code !== row.project_product_code">产品编码：{{ row.catalog_code }}</small>
              <small v-if="row.mapped_sku_id">SKU：{{ row.mapped_sku_name || row.mapped_sku_id }}</small>
            </template>
          </template>
        </el-table-column>
        <el-table-column v-if="canReadPrices" label="产品单价" min-width="130" align="right">
          <template #default="{ row }">{{ row.unit_price ?? '待计价' }}</template>
        </el-table-column>
        <el-table-column v-if="canReadPrices" label="总价" min-width="130" align="right">
          <template #default="{ row }">{{ row.subtotal ?? '待计价' }}</template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.quantity-detail-page { display: grid; gap: 10px; }
.sheet-heading { display: flex; justify-content: space-between; align-items: center; gap: 14px; }
.heading-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 10px; }
h2, p { margin: 0; }
.eyebrow, .muted { color: var(--color-text-muted); }
.total { color: var(--color-text-secondary); text-align: right; }
.total strong { display: block; color: var(--color-text-primary); font-size: 22px; }
.version-selector { display: flex; align-items: center; flex-wrap: wrap; gap: var(--spacing-card); margin-top: var(--spacing-section); }
.version-select { width: 320px; max-width: 100%; }
.version-hint { color: var(--color-text-muted); font-size: var(--font-size-caption); }

.quantity-component-panel { padding: 0; overflow: hidden; }
.quantity-component-panel .panel-heading { margin: 0; padding: 14px 16px; border-bottom: 1px solid var(--color-border); }
h3 { margin: 0 0 4px; color: var(--color-text-heading); font-size: var(--font-size-title); }
.detail-count { color: var(--color-text-secondary); font-size: var(--font-size-caption); white-space: nowrap; }
small { display: block; color: var(--color-text-muted); }
.error { color: var(--color-danger); }
@media (max-width: 900px) { .sheet-heading, .quantity-component-panel .panel-heading { align-items: flex-start; flex-direction: column; } .heading-actions { align-items: flex-start; } .total { text-align: left; } }
</style>

<style scoped>
.embedded { gap: var(--spacing-card); }
.embedded > .content-panel { padding: 0; border: 0; box-shadow: none; }
.embedded .version-selector { margin: 0; }
.inline-total { margin-left: auto; color: var(--color-text-secondary); font-size: var(--font-size-caption); }
.inline-total strong { color: var(--color-text-heading); }
</style>

<style scoped>
.detail-filters { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-card); padding: var(--spacing-card); }
.detail-filters .el-input { width: 220px; max-width: 100%; }
.embedded .detail-filters { padding: 0 0 var(--spacing-card); }
</style>
