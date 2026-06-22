<script setup lang="ts">
import { ref, watch } from "vue";
import { useQuantityStore } from "../../stores/quantity";
import type { QuantityPart, QuantitySkuCandidate } from "../../quantity/quantity.types";

const props = defineProps<{ visible: boolean; part: QuantityPart | null }>();
const emit = defineEmits<{ close: []; select: [skuId: string] }>();
const store = useQuantityStore();

const keyword = ref("");
const results = ref<QuantitySkuCandidate[]>([]);
const loading = ref(false);
const error = ref("");

watch(() => props.visible, (visible) => {
  if (visible) void search();
});

async function search() {
  loading.value = true;
  error.value = "";
  try {
    results.value = await store.searchSkus(keyword.value);
  } catch {
    error.value = "材料库查询失败";
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div v-if="visible" class="dialog-backdrop" @click.self="emit('close')">
    <section class="mapping-dialog" role="dialog" aria-modal="true">
      <header><div><h3>选择材料 SKU</h3><p>{{ part?.name }} · {{ part?.material_tag }}</p></div><button @click="emit('close')">×</button></header>
      <div class="search-row"><input v-model="keyword" placeholder="请输入关键词搜索材料" @keyup.enter="search"><button @click="search">搜索</button></div>
      <p v-if="error" class="error">{{ error }}</p>
      <p v-else-if="loading" class="muted">正在加载材料…</p>
      <ul v-else class="sku-list">
        <li v-for="sku in results" :key="sku.id"><div><strong>{{ sku.name }}</strong><small>{{ sku.code }} · {{ sku.brandName }} · {{ sku.spec }}</small></div><button @click="emit('select', sku.id)">确认映射</button></li>
        <li v-if="results.length === 0" class="muted">未找到匹配的材料</li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.dialog-backdrop { position: fixed; inset: 0; display: grid; place-items: center; background: rgb(15 23 42 / 36%); z-index: 20; }
.mapping-dialog { width: min(620px, calc(100vw - 32px)); max-height: 72vh; overflow: auto; padding: 20px; border-radius: 12px; background: #fff; box-shadow: 0 24px 48px rgb(15 23 42 / 22%); }
header, .search-row, .sku-list li { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
h3, p { margin: 0; } header p, small, .muted { color: var(--color-text-muted); } header button { border: 0; background: none; font-size: 24px; cursor: pointer; }
.search-row { margin: 18px 0; } input { flex: 1; padding: 8px 10px; border: 1px solid var(--color-border); border-radius: 6px; }
.sku-list { margin: 0; padding: 0; list-style: none; } .sku-list li { padding: 12px 0; border-top: 1px solid var(--color-border); }
small { display: block; margin-top: 4px; } button { cursor: pointer; } .error { color: #dc2626; }
</style>
