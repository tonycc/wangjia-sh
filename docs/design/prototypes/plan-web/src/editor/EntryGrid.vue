<template>
  <div class="entries">
    <button v-for="entry in entries" :key="entry.id" :class="{ on: entry.id === active }" :aria-pressed="entry.id === active" @click="$emit('pick', entry)">
      <svg :viewBox="entry.viewBox" aria-hidden="true"><Shapes :shapes="entry.shapes" :ink="entry.ink" /></svg>
      <span>{{ entry.label }}</span>
    </button>
    <p v-if="!entries.length">没有找到</p>
  </div>
</template>

<script setup lang="ts">
import type { FurnitureCatalogEntry } from "@plan-editor-vue/furnitureCatalog";
import Shapes from "../ui/Shapes.vue";
defineProps<{ entries: FurnitureCatalogEntry[]; active: string | null }>();
defineEmits<{ pick: [entry: FurnitureCatalogEntry] }>();
</script>

<style scoped>
.entries { display: grid; flex: 1; grid-template-columns: repeat(3, minmax(0, 1fr)); align-content: start; gap: 6px; min-height: 0; overflow-y: auto; padding: 0 16px 20px; }
button { display: grid; justify-items: center; gap: 4px; padding: 8px 4px; border: 1.5px solid transparent; border-radius: 10px; font-size: 13px; line-height: 1.3; }
button:hover { background: var(--paper); }
button.on { border-color: var(--accent); background: var(--tint); }
svg { width: 100%; height: 52px; }
p { grid-column: 1 / -1; padding: 28px 0; color: var(--muted); text-align: center; }
@media (max-width: 767px) {
  .entries { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
</style>
