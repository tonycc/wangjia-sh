<script setup lang="ts">
import type { QuantityPart } from "../../api/quantity";

defineProps<{
  parts: QuantityPart[];
  canWrite: boolean;
  canReadPrices: boolean;
}>();

const emit = defineEmits<{
  map: [part: QuantityPart];
  save: [part: QuantityPart, input: { quantity?: string; notes?: string }];
}>();

function saveQuantity(part: QuantityPart, event: Event) {
  emit("save", part, { quantity: (event.target as HTMLInputElement).value });
}

function saveNotes(part: QuantityPart, event: Event) {
  emit("save", part, { notes: (event.target as HTMLInputElement).value });
}
</script>

<template>
  <div class="part-table-wrap">
    <table class="part-table">
      <thead>
        <tr>
          <th>部品</th>
          <th>材料标签</th>
          <th>数量</th>
          <th>物料</th>
          <th v-if="canReadPrices">单价</th>
          <th v-if="canReadPrices">小计</th>
          <th>备注</th>
          <th v-if="canWrite">操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="part in parts" :key="part.id">
          <td><strong>{{ part.name }}</strong><small>{{ part.code }}</small></td>
          <td>{{ part.material_tag }}</td>
          <td>
            <input
              v-if="canWrite"
              class="quantity-input"
              :value="part.quantity"
              type="number"
              min="0.0001"
              @change="saveQuantity(part, $event)"
            >
            <span v-else>{{ part.quantity }}</span>
            <span class="unit">{{ part.unit }}</span>
          </td>
          <td>{{ part.mapped_sku_name || "待匹配" }}</td>
          <td v-if="canReadPrices">{{ part.unit_price || "--" }}</td>
          <td v-if="canReadPrices">{{ part.subtotal || "--" }}</td>
          <td>
            <input
              v-if="canWrite"
              class="notes-input"
              :value="part.notes || ''"
              placeholder="填写备注"
              @change="saveNotes(part, $event)"
            >
            <span v-else>{{ part.notes || "--" }}</span>
          </td>
          <td v-if="canWrite"><button class="link-button" @click="emit('map', part)">匹配物料</button></td>
        </tr>
        <tr v-if="parts.length === 0"><td :colspan="canReadPrices ? 8 : 6" class="empty">暂无部品</td></tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.part-table-wrap { overflow-x: auto; }
.part-table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; color: var(--color-text-secondary); background: #f8fafc; font-weight: 600; }
th, td { padding: 12px; border-bottom: 1px solid var(--color-border); white-space: nowrap; }
td small { display: block; margin-top: 3px; color: var(--color-text-muted); }
.unit { margin-left: 5px; color: var(--color-text-muted); }
.quantity-input { width: 62px; }
.notes-input { width: 120px; }
.link-button { padding: 0; border: 0; background: none; color: var(--color-primary); cursor: pointer; }
.empty { padding: 24px; text-align: center; color: var(--color-text-muted); }
</style>
