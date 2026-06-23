<script setup lang="ts">
import { computed } from "vue";
import type { QuantityComparison } from "../../api/quantity";

const props = defineProps<{ comparison: QuantityComparison | null; canReadPrices: boolean }>();
const labels: Record<string, string> = { quantity: "数量", sku_id: "物料", unit_price: "单价" };

const rows = computed(() => (props.comparison?.changed || []).map((item) => {
  const row = item as { key: string; fields: string[]; before: Record<string, unknown>; after: Record<string, unknown> };
  const fields = row.fields.filter((field) => props.canReadPrices || field !== "unit_price");
  return { ...row, fields };
}).filter((item) => item.fields.length > 0));

function value(item: Record<string, unknown>, field: string) { return String(item[field] ?? "--"); }
</script>

<template>
  <section class="content-panel"><div class="heading"><div><h3>版本对比</h3><p>查看组件、部品、数量和物料的版本差异。</p></div></div>
    <table><thead><tr><th>对象</th><th>变更项</th><th>变更前</th><th>变更后</th></tr></thead><tbody><tr v-for="row in rows" :key="row.key"><td>{{ row.key }}</td><td>{{ row.fields.map((field) => labels[field] || field).join("、") }}</td><td>{{ row.fields.map((field) => value(row.before, field)).join(" / ") }}</td><td>{{ row.fields.map((field) => value(row.after, field)).join(" / ") }}</td></tr><tr v-if="rows.length === 0"><td colspan="4" class="empty">请选择两个运营版本查看差异</td></tr></tbody></table>
  </section>
</template>

<style scoped>
h3, p { margin: 0; } p { color: var(--color-text-muted); } .heading { margin-bottom: 12px; } table { width: 100%; border-collapse: collapse; } th, td { padding: 10px; border-bottom: 1px solid var(--color-border); text-align: left; vertical-align: top; } th { color: var(--color-text-secondary); background: #f8fafc; } .empty { color: var(--color-text-muted); text-align: center; }
</style>
