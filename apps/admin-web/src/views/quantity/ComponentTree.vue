<script setup lang="ts">
import { computed } from "vue";
import type { QuantityPart } from "../../api/quantity";

const props = defineProps<{ parts: QuantityPart[]; selectedComponentId: string | null }>();
const emit = defineEmits<{ select: [componentId: string | null] }>();

const groups = computed(() => Object.entries(
  props.parts.reduce<Record<string, QuantityPart[]>>((result, part) => {
    (result[part.component_id] ||= []).push(part);
    return result;
  }, {}),
));
</script>

<template>
  <aside class="component-tree">
    <button :class="{ active: selectedComponentId === null }" @click="emit('select', null)">全部组件</button>
    <button v-for="[componentId, items] in groups" :key="componentId" :class="{ active: selectedComponentId === componentId }" @click="emit('select', componentId)">
      <span>{{ items[0]?.component_name || `组件 ${componentId.slice(0, 8)}` }}</span><small>{{ items.length }} 个部品</small>
    </button>
  </aside>
</template>

<style scoped>
.component-tree { display: flex; flex-direction: column; gap: 4px; }
.component-tree button { display: flex; justify-content: space-between; gap: 8px; padding: 9px 10px; border: 0; border-radius: 6px; color: var(--color-text-primary); background: transparent; text-align: left; cursor: pointer; }
.component-tree button:hover, .component-tree button.active { color: var(--color-primary); background: var(--color-primary-light); }
small { color: var(--color-text-muted); }
</style>
