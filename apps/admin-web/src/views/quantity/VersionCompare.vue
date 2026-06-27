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
  <div class="version-compare">
    <table class="diff-table">
      <thead>
        <tr>
          <th>对象</th>
          <th>变更项</th>
          <th>变更前</th>
          <th>变更后</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.key">
          <td>{{ row.key }}</td>
          <td>{{ row.fields.map((field) => labels[field] || field).join("、") }}</td>
          <td>{{ row.fields.map((field) => value(row.before, field)).join(" / ") }}</td>
          <td>{{ row.fields.map((field) => value(row.after, field)).join(" / ") }}</td>
        </tr>
        <tr v-if="rows.length === 0">
          <td colspan="4" class="empty">在版本列表中勾选两个版本进行方案对比</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.diff-table {
  width: 100%;
  border-collapse: collapse;
}
.diff-table th,
.diff-table td {
  padding: 10px 14px;
  border-bottom: 1px solid var(--color-border);
  text-align: left;
  vertical-align: top;
}
.diff-table tr:last-child td {
  border-bottom: 0;
}
.diff-table th {
  color: var(--color-text-secondary);
  font-size: var(--font-size-badge);
  font-weight: var(--font-weight-title);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  background: var(--color-bg-page);
}
.empty {
  color: var(--color-text-muted);
  text-align: center;
}
</style>
