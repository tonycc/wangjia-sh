<script setup lang="ts">
import { ref } from "vue";
import { useQuoteStore, type BomItemResponse } from "../../stores/quote";
import BomEditDialog from "./BomEditDialog.vue";
import SkuMappingDialog from "./SkuMappingDialog.vue";

defineProps<{
  bomItems: BomItemResponse[];
  canWrite: boolean;
  quoteId: string;
}>();

const store = useQuoteStore();

const editDialogVisible = ref(false);
const editingItem = ref<BomItemResponse | null>(null);

const mappingDialogVisible = ref(false);
const mappingItem = ref<BomItemResponse | null>(null);

function openEdit(item: BomItemResponse) {
  editingItem.value = item;
  store.initBomDraft(item);
  editDialogVisible.value = true;
}

function openMapping(item: BomItemResponse) {
  mappingItem.value = item;
  mappingDialogVisible.value = true;
}

function isUnmapped(item: BomItemResponse): boolean {
  return !item.mapped_sku_id;
}

function tableRowClassName({ row }: { row: BomItemResponse }): string {
  return isUnmapped(row) ? "unmapped-row" : "";
}

function formatPrice(val: string | null | undefined): string {
  if (!val) return "-";
  return `¥ ${parseFloat(val).toFixed(2)}`;
}
</script>

<template>
  <div class="bom-table-wrap">
    <el-table
      :data="bomItems"
      style="width: 100%"
      size="small"
      :row-class-name="tableRowClassName"
    >
      <el-table-column prop="surface_type" label="表面类型" width="110" />
      <el-table-column prop="material_tag" label="材料标签" min-width="150" />
      <el-table-column prop="quantity" label="数量" width="100" />
      <el-table-column prop="unit" label="单位" width="70" />
      <el-table-column label="映射 SKU" width="170">
        <template #default="{ row }">
          <template v-if="row.mapped_sku_id">
            <div class="sku-info">
              <span class="code-text">{{ row.sku_code_snapshot || "-" }}</span>
              <span class="sku-name">{{ row.sku_name_snapshot || "-" }}</span>
            </div>
          </template>
          <el-tag v-else size="small" type="warning">未映射</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="品牌" width="100">
        <template #default="{ row }">
          {{ row.brand_name_snapshot || "-" }}
        </template>
      </el-table-column>
      <el-table-column label="单价" width="110">
        <template #default="{ row }">
          {{ formatPrice(row.unit_price_snapshot) }}
        </template>
      </el-table-column>
      <el-table-column label="小计" width="110">
        <template #default="{ row }">
          {{ formatPrice(row.subtotal) }}
        </template>
      </el-table-column>
      <el-table-column label="备注" min-width="140">
        <template #default="{ row }">
          {{ row.notes || "-" }}
        </template>
      </el-table-column>
      <el-table-column v-if="canWrite" label="操作" width="145" fixed="right">
        <template #default="{ row }">
          <el-button size="small" text @click="openEdit(row)">
            编辑
          </el-button>
          <el-button size="small" text type="primary" @click="openMapping(row)">
            映射
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-empty
      v-if="bomItems.length === 0"
      description="暂无材料项"
      :image-size="60"
    />

    <BomEditDialog
      v-model:visible="editDialogVisible"
      :item="editingItem"
    />

    <SkuMappingDialog
      v-if="canWrite"
      v-model:visible="mappingDialogVisible"
      :item="mappingItem"
      :quote-id="quoteId"
      @mapped="mappingDialogVisible = false"
    />
  </div>
</template>

<style scoped>
.bom-table-wrap {
  padding: 0;
}
.sku-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sku-name {
  font-size: 12px;
  color: #667166;
}
:deep(.unmapped-row) {
  background-color: #fdf6e3;
}
</style>
