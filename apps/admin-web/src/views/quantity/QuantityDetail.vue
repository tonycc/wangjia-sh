<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useIdentityStore } from "../../stores/identity";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantityPart } from "../../quantity/quantity.types";
import QuantityExportModal from "./QuantityExportModal.vue";

const props = defineProps<{ sheetId: string; operationVersionId?: string; embedded?: boolean }>();
const store = useQuantityStore();
const identity = useIdentityStore();
const router = useRouter();
const canReadPrices = computed(
  () =>
    identity.hasPermission("quantity:price:read")
    && (identity.roles.length === 0 || identity.roles.includes("project-ops")),
);
const canExport = computed(() => identity.hasPermission("quantity:export"));
const exportModalVisible = ref(false);

const embeddedVersionId = ref<string>();
const requestedVersionId = computed(() => props.embedded ? embeddedVersionId.value : props.operationVersionId);
const activeSheet = computed(() =>
  store.currentSheet?.id === props.sheetId ? store.currentSheet : null,
);
const operationVersions = computed(() => activeSheet.value?.operation_versions ?? []);
// 当前展示的运营版本：优先取路由传入的 operationVersionId，缺省时回退到第一个版本。
const activeVersionId = computed(() => requestedVersionId.value ?? operationVersions.value[0]?.id);

const versionGroups = computed(() => (activeSheet.value?.model_versions ?? []).map((model) => ({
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

function sheetStatusTag(status?: string | null): { type: "success" | "info"; label: string } {
  if (status === "active") return { type: "success", label: "正常" };
  return { type: "info", label: status || "未知" };
}

function goVersions() {
  void router.push(`/supply/quantities/${encodeURIComponent(props.sheetId)}/versions`);
}

function openExport() {
  exportModalVisible.value = true;
}

const parts = computed(() => activeSheet.value?.parts ?? []);
const componentKeyword = ref("");
const productKeyword = ref("");
const unmatchedOnly = ref(false);
function hasMatchedProduct(part: QuantityPart) {
  return Boolean(part.project_product_id || part.mapped_sku_id);
}
function matchedProductName(part: QuantityPart) {
  if (part.project_product_id) return part.product_name || "已关联项目产品";
  if (part.mapped_sku_id) return part.mapped_sku_name || "已匹配产品";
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
  <div v-loading="store.detailLoading" class="quantity-detail-page" :class="{ embedded: props.embedded }">
    <el-alert
      v-if="store.error && !activeSheet"
      :title="store.error"
      type="error"
      show-icon
      @close="store.error = ''"
    />

    <section v-if="activeSheet" class="content-panel">
      <div v-if="!embedded" class="sheet-heading">
        <div>
          <p class="eyebrow">{{ activeSheet.project_code }}</p>
          <div class="title-row">
            <h2>{{ activeSheet.name }}</h2>
            <el-tag size="small" :type="sheetStatusTag(activeSheet.status).type" disable-transitions>
              {{ sheetStatusTag(activeSheet.status).label }}
            </el-tag>
          </div>
        </div>
        <div class="heading-actions">
          <div class="quick-nav">
            <el-button size="small" plain @click="goVersions">版本管理</el-button>
            <el-button v-if="canExport" size="small" plain @click="openExport">导出</el-button>
          </div>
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

    <section v-if="activeSheet" class="content-panel quantity-component-panel">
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
      <el-table :data="filteredParts" row-key="id" class="data-table quantity-component-table" style="width: 100%"
        :empty-text="parts.length ? '没有符合筛选条件的明细' : '暂无组件算量明细'">
        <el-table-column label="组件名称 / 算量项" width="165" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="component-item-cell">
              <strong class="component-name">{{ row.component_name || `组件 ${row.component_id}` }}</strong>
              <div class="item-cell">
                <span class="item-name">{{ row.name }}</span>
                <span v-if="row.material_tag && row.material_tag !== row.name" class="tag primary">{{ row.material_tag }}</span>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="匹配产品" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <div v-if="hasMatchedProduct(row)" class="product-info">
              <span class="sku-name">{{ matchedProductName(row) }}</span>
              <template v-if="row.project_product_id">
                <small v-if="row.project_product_code">项目产品编码：{{ row.project_product_code }}</small>
                <small v-if="row.catalog_code && row.catalog_code !== row.project_product_code">产品编码：{{ row.catalog_code }}</small>
              </template>
            </div>
            <span v-else class="muted">{{ matchedProductName(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="产品图片" width="72" align="center">
          <template #default="{ row }">
            <el-image
              v-if="row.primary_image_url"
              :src="row.primary_image_url"
              :preview-src-list="[row.primary_image_url]"
              preview-teleported
              fit="cover"
              class="product-thumb"
            />
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="规格" min-width="96" show-overflow-tooltip>
          <template #default="{ row }">{{ row.spec || "—" }}</template>
        </el-table-column>
        <el-table-column label="型号" min-width="96" show-overflow-tooltip>
          <template #default="{ row }">{{ row.model || "—" }}</template>
        </el-table-column>
        <el-table-column label="数量" min-width="84" align="right">
          <template #default="{ row }">
            <span class="numeric-cell">{{ displayQuantity(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="单位" width="68">
          <template #default="{ row }">
            <span class="nowrap-cell">{{ displayUnit(row.unit) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canReadPrices" label="产品单价" min-width="96" align="right">
          <template #default="{ row }">
            <span class="numeric-cell" :class="{ muted: row.unit_price == null }">{{ row.unit_price ?? '待计价' }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canReadPrices" label="总价" min-width="96" align="right">
          <template #default="{ row }">
            <span class="numeric-cell" :class="{ muted: row.subtotal == null }">{{ row.subtotal ?? '待计价' }}</span>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <QuantityExportModal
      v-if="activeSheet"
      v-model:visible="exportModalVisible"
      :sheet-id="activeSheet.id"
      :sheet-name="activeSheet.name"
      :project-code="activeSheet.project_code"
      :default-operation-version-id="activeVersionId"
      :model-versions="activeSheet.model_versions"
      :operation-versions="activeSheet.operation_versions"
    />
  </div>
</template>

<style scoped>
.quantity-detail-page { display: grid; gap: 10px; }
.sheet-heading { display: flex; justify-content: space-between; align-items: center; gap: 14px; }
.title-row { display: flex; align-items: center; gap: 10px; margin-top: 4px; }
.heading-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 10px; }
.quick-nav { display: inline-flex; align-items: center; gap: 8px; }
h2, p { margin: 0; }
.eyebrow, .muted { color: var(--color-text-muted); }
.total { color: var(--color-text-secondary); text-align: right; }
.total strong { display: block; color: var(--color-text-primary); font-size: 22px; font-variant-numeric: tabular-nums; }
.version-selector { display: flex; align-items: center; flex-wrap: wrap; gap: var(--spacing-card); margin-top: var(--spacing-section); }
.version-select { width: 320px; max-width: 100%; }
.version-hint { color: var(--color-text-muted); font-size: var(--font-size-caption); }

.quantity-component-panel { padding: 0; overflow: hidden; }
.quantity-component-panel .panel-heading { margin: 0; padding: 14px 16px; border-bottom: 1px solid var(--color-border); display: flex; justify-content: space-between; align-items: center; gap: 14px; }
h3 { margin: 0 0 4px; color: var(--color-text-heading); font-size: var(--font-size-title); }
.detail-count { color: var(--color-text-secondary); font-size: var(--font-size-caption); white-space: nowrap; }
.nowrap-cell { white-space: nowrap; }
.numeric-cell { font-variant-numeric: tabular-nums; white-space: nowrap; }

/* 对齐同步记录详情页的组件表视觉风格 */
.quantity-component-table :deep(.el-table__header-wrapper th) {
  background: var(--color-bg-base);
  border-bottom: 1px solid var(--color-border);
  padding: 11px 0;
}
.quantity-component-table :deep(.el-table__header-wrapper th .cell) {
  white-space: nowrap;
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}
.quantity-component-table :deep(.el-table__body tr) {
  background: #fbfcfe;
}
.quantity-component-table :deep(.el-table__body tr:hover > td.el-table__cell) {
  background: var(--color-bg-page);
}
.quantity-component-table :deep(.el-table__body td.el-table__cell) {
  padding: 11px 0;
  border-bottom: 1px solid var(--color-border);
  vertical-align: middle;
}

.component-item-cell {
  display: grid;
  gap: 4px;
}
.component-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-heading);
}
.item-cell {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.item-name {
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
}
.product-info {
  display: grid;
  gap: 2px;
}
.product-thumb {
  width: 44px;
  height: 44px;
  border-radius: 6px;
  border: 1px solid var(--color-border);
  display: block;
  margin: 0 auto;
}
.sku-name {
  color: var(--color-text-primary);
  font-weight: var(--font-weight-title);
}
.tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  border-radius: var(--radius-tag);
  font-size: var(--font-size-caption);
  font-weight: var(--font-weight-badge);
  line-height: 1.5;
}
.tag.primary {
  color: var(--color-primary);
  background: var(--color-primary-light);
}
small { display: block; color: var(--color-text-muted); font-size: var(--font-size-caption); line-height: 1.4; }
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
