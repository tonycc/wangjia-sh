<script setup lang="ts">
import { ref, watch } from "vue";
import type { QuantityExport } from "../../api/quantity";

const props = defineProps<{ visible: boolean; operationVersionId: string | null; canIncludePrices: boolean; exports: QuantityExport[] }>();
const emit = defineEmits<{ close: []; request: [input: { operation_version_id: string; format: string; template: string; include_prices: boolean }] }>();
const format = ref("excel");
const template = ref("detailed");
const includePrices = ref(false);

watch(() => props.visible, (visible) => { if (!visible) includePrices.value = false; });
function submit() { if (props.operationVersionId) emit("request", { operation_version_id: props.operationVersionId, format: format.value, template: template.value, include_prices: props.canIncludePrices && includePrices.value }); }
</script>

<template>
  <div v-if="visible" class="dialog-backdrop" @click.self="emit('close')"><section class="dialog"><header><h3>导出算量单</h3><button @click="emit('close')">×</button></header><label>格式<select v-model="format"><option value="excel">Excel</option><option value="pdf">PDF</option></select></label><label>模板<select v-model="template"><option value="detailed">明细模板</option><option value="simple">简洁模板</option></select></label><label v-if="canIncludePrices" class="check"><input v-model="includePrices" type="checkbox"> 包含价格</label><p v-else class="muted">当前角色只能导出不含价格的文件。</p><button class="primary-action" :disabled="!operationVersionId" @click="submit">创建导出</button><h4>导出记录</h4><ul><li v-for="item in exports" :key="item.id">{{ item.format.toUpperCase() }} · {{ item.include_prices ? "含价" : "不含价" }} · {{ item.status }}</li><li v-if="exports.length === 0" class="muted">暂无导出记录</li></ul></section></div>
</template>

<style scoped>
.dialog-backdrop { position: fixed; inset: 0; display: grid; place-items: center; z-index: 20; background: rgb(15 23 42 / 36%); } .dialog { display: grid; gap: 12px; width: min(420px, calc(100vw - 32px)); padding: 20px; border-radius: 12px; background: #fff; } header { display: flex; justify-content: space-between; } h3, h4, p { margin: 0; } header button { border: 0; background: none; font-size: 24px; cursor: pointer; } label { display: grid; gap: 5px; } select { padding: 8px; border: 1px solid var(--color-border); border-radius: 6px; } .check { display: block; } .muted { color: var(--color-text-muted); } ul { margin: 0; padding-left: 18px; }
</style>
