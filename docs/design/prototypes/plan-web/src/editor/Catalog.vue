<template>
  <div class="catalog">
    <div class="word"><Icon name="search" :size="18" /><input id="furniture-word" v-model="keyword" placeholder="搜索家具" aria-label="搜索家具" /></div>
    <div class="groups">
      <button v-for="name in FURNITURE_GROUPS" :key="name" class="chip" :class="{ on: group === name }" @click="group = name">{{ name }}</button>
    </div>
    <EntryGrid :entries="shown" :active="active" @pick="$emit('pick', $event)" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { FURNITURE_GROUPS, filterFurnitureCatalog, type FurnitureCatalogEntry, type FurnitureGroup } from "@plan-editor-vue/furnitureCatalog";
import Icon from "../ui/Icon.vue";
import EntryGrid from "./EntryGrid.vue";

const props = defineProps<{ entries: FurnitureCatalogEntry[]; active: string | null }>();
defineEmits<{ pick: [entry: FurnitureCatalogEntry] }>();
const keyword = ref("");
const group = ref<FurnitureGroup>("全部");
const shown = computed(() => filterFurnitureCatalog(props.entries, keyword.value.trim() ? "全部" : group.value, keyword.value));
</script>

<style scoped>
.catalog { display: flex; flex: 1; flex-direction: column; gap: 12px; min-height: 0; }
.word { display: flex; flex: none; align-items: center; gap: 8px; height: 40px; margin: 0 16px; padding: 0 12px; border-radius: 10px; background: var(--paper); }
.word input { flex: 1; width: 100%; height: 100%; border: 0; outline: none; background: none; font-size: 15px; }
.word:focus-within { box-shadow: 0 0 0 2px var(--accent); }
.groups { display: flex; flex: none; flex-wrap: wrap; gap: 6px; padding: 0 16px; }
.groups .chip { height: 29px; padding: 0 10px; font-size: 13px; }
@media (max-width: 767px) {
  .word input { font-size: 16px; }
  .groups { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
  .groups .chip { height: 34px; padding: 0 13px; font-size: 14px; }
}
</style>
