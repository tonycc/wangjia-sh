<script setup lang="ts">
import { computed, ref } from "vue";
import type { ProductItem } from "../../api/material";
import type { QuantityPart } from "../../api/quantity";
import ProductPicker from "./ProductPicker.vue";
import { useLocalPagination } from "../../composables/useLocalPagination";

const props = defineProps<{
  parts: QuantityPart[];
  canWrite: boolean;
  canReadPrices: boolean;
}>();

const emit = defineEmits<{
  map: [part: QuantityPart, skuId: string | null];
  save: [part: QuantityPart, input: { notes?: string }];
}>();

const openPartId = ref<string | null>(null);
const {
  currentPage,
  pageSize,
  total,
  pagedItems: pagedParts,
} = useLocalPagination(computed(() => props.parts));

function togglePopover(part: QuantityPart, visible: boolean) {
  openPartId.value = visible ? part.id : null;
}

function productLabel(product: ProductItem): string {
  const suffix = product.model || product.system_code || product.code;
  return `${product.name} · ${suffix}`;
}

function onSelectProduct(part: QuantityPart, product: ProductItem) {
  emit("map", part, product.id);
  openPartId.value = null;
}

function clearMapping(part: QuantityPart) {
  emit("map", part, null);
  openPartId.value = null;
}

function saveNotes(part: QuantityPart, value: string) {
  emit("save", part, { notes: value });
}
</script>

<template>
  <el-table
    class="data-table"
    :data="pagedParts"
    empty-text="暂无部品"
    size="small"
    style="width: 100%"
  >
    <el-table-column label="部品" min-width="160">
      <template #default="{ row }">
        <div class="part-cell">
          <strong>{{ row.name }}</strong>
          <small>{{ row.code }}</small>
        </div>
      </template>
    </el-table-column>
    <el-table-column label="材料标签" min-width="120">
      <template #default="{ row }">{{ row.material_tag }}</template>
    </el-table-column>
    <el-table-column label="数量" min-width="110">
      <template #default="{ row }">
        <div class="quantity-cell">
          <span>{{ row.quantity }}</span>
          <span class="unit">{{ row.unit }}</span>
        </div>
      </template>
    </el-table-column>
    <el-table-column label="物料" min-width="220">
      <template #default="{ row }">
        <div v-if="canWrite" class="material-cell">
          <el-popover
            :visible="openPartId === row.id"
            placement="bottom-start"
            :width="360"
            trigger="click"
            popper-class="product-picker-popper"
            @update:visible="(val: boolean) => togglePopover(row, val)"
          >
            <template #reference>
              <button
                type="button"
                class="sku-trigger"
                :class="{ 'is-empty': !row.mapped_sku_id }"
                data-action="open-picker"
              >
                <span v-if="row.mapped_sku_id" class="sku-trigger-label">{{ row.mapped_sku_name || row.mapped_sku_id }}</span>
                <span v-else class="sku-trigger-label">选择物料中心产品</span>
                <span class="sku-trigger-arrow" aria-hidden="true">▾</span>
              </button>
            </template>
            <div v-if="openPartId === row.id" class="picker-host">
              <ProductPicker @select="(product: ProductItem) => onSelectProduct(row, product)" />
              <div v-if="row.mapped_sku_id" class="picker-actions">
                <el-button link type="danger" size="small" data-action="clear-mapping" @click="clearMapping(row)">
                  清除匹配
                </el-button>
              </div>
            </div>
          </el-popover>
        </div>
        <span v-else>{{ row.mapped_sku_name || "待匹配" }}</span>
      </template>
    </el-table-column>
    <el-table-column v-if="canReadPrices" label="单价" min-width="100">
      <template #default="{ row }">{{ row.unit_price || "--" }}</template>
    </el-table-column>
    <el-table-column v-if="canReadPrices" label="小计" min-width="100">
      <template #default="{ row }">{{ row.subtotal || "--" }}</template>
    </el-table-column>
    <el-table-column label="备注" min-width="140">
      <template #default="{ row }">
        <el-input
          v-if="canWrite"
          class="notes-input"
          :model-value="row.notes || ''"
          placeholder="填写备注"
          size="small"
          @change="(val: string) => saveNotes(row, val)"
        />
        <span v-else>{{ row.notes || "--" }}</span>
      </template>
    </el-table-column>
  </el-table>
  <div v-if="total > 0" class="table-footer">
    <span class="footer-total">共 {{ total }} 个部品</span>
    <el-pagination
      v-model:current-page="currentPage"
      v-model:page-size="pageSize"
      :page-sizes="[10, 20, 50, 100]"
      :total="total"
      background
      layout="total, sizes, prev, pager, next"
      size="small"
    />
  </div>
</template>

<style scoped>
.part-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.part-cell small {
  color: var(--color-text-muted);
  font-size: var(--font-size-badge);
}

.quantity-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}

.unit {
  color: var(--color-text-muted);
  font-size: var(--font-size-badge);
}

.material-cell {
  width: 100%;
}

.sku-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  min-height: 30px;
  padding: 4px 10px;
  border: 1px solid var(--color-border, #e5e7eb);
  border-radius: 6px;
  background: var(--color-surface, #fff);
  color: var(--color-text-primary, #111827);
  font: inherit;
  font-size: var(--font-size-body, 13px);
  text-align: left;
  cursor: pointer;
}

.sku-trigger:hover {
  border-color: var(--color-primary, #2563eb);
}

.sku-trigger.is-empty {
  color: var(--color-text-muted, #6b7280);
}

.sku-trigger-label {
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.sku-trigger-arrow {
  flex-shrink: 0;
  color: var(--color-text-muted, #9ca3af);
  font-size: var(--font-size-caption, 12px);
}

.picker-host {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.picker-actions {
  display: flex;
  justify-content: flex-end;
}

.notes-input {
  width: 100%;
}
</style>

<style>
.product-picker-popper.el-popover.el-popper {
  padding: 0;
  overflow: visible;
}
</style>
