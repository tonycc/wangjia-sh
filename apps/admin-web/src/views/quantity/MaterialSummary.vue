<script setup lang="ts">
import { computed } from "vue";
import type { QuantityPart } from "../../api/quantity";

const props = defineProps<{ parts: QuantityPart[]; canReadPrices: boolean }>();

const rows = computed(() => Object.values(props.parts.reduce<Record<string, { name: string; quantity: number; unit: string; subtotal: number }>>((result, part) => {
  const key = part.mapped_sku_name || `未匹配：${part.material_tag}`;
  const row = result[key] ||= { name: key, quantity: 0, unit: part.unit, subtotal: 0 };
  row.quantity += Number(part.quantity);
  row.subtotal += Number(part.subtotal || 0);
  return result;
}, {})));
</script>

<template>
  <section class="content-panel"><div class="heading"><div><h3>材料汇总</h3><p>按已匹配 SKU 汇总当前运营版本用量。</p></div></div>
    <table><thead><tr><th>物料</th><th>用量</th><th v-if="canReadPrices">小计</th></tr></thead><tbody><tr v-for="row in rows" :key="row.name"><td>{{ row.name }}</td><td>{{ row.quantity }} {{ row.unit }}</td><td v-if="canReadPrices">{{ row.subtotal.toFixed(2) }}</td></tr><tr v-if="rows.length === 0"><td :colspan="canReadPrices ? 3 : 2" class="empty">暂无材料汇总</td></tr></tbody></table>
  </section>
</template>

<style scoped>
h3, p { margin: 0; } p { color: var(--color-text-muted); } .heading { margin-bottom: 12px; } table { width: 100%; border-collapse: collapse; } th, td { padding: 10px; border-bottom: 1px solid var(--color-border); text-align: left; } th { color: var(--color-text-secondary); background: #f8fafc; } .empty { color: var(--color-text-muted); text-align: center; }
</style>
