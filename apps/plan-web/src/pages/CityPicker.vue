<template>
  <div class="cities">
    <div class="field"><input v-model="keyword" placeholder="城市名称" aria-label="搜索城市" autocomplete="off" @keydown.enter="!$event.isComposing && matched[0] && $emit('pick', matched[0])" /></div>
    <div v-if="keyword.trim()" class="chips">
      <button v-for="city in matched" :key="city.id" class="chip" @click="$emit('pick', city)">{{ city.name }}</button>
      <p v-if="!matched.length">没有找到「{{ keyword.trim() }}」</p>
    </div>
    <template v-else>
      <div class="chips popular">
        <button v-for="city in popular" :key="city.id" class="chip" :class="{ on: city.id === current?.id }" @click="$emit('pick', city)">{{ city.name }}</button>
      </div>
      <section v-for="province in areas.provinces" :key="province.id">
        <h3>{{ province.name }}</h3>
        <div class="chips">
          <button v-for="city in province.cities" :key="city.id" class="chip" :class="{ on: city.id === current?.id }" @click="$emit('pick', city)">{{ city.name }}</button>
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { matchesPopular } from "@tonycc/plan-editor-vue";
import type { Areas } from "../api/client";
import type { City } from "../recent";

const props = defineProps<{ areas: Areas; current: City | null }>();
defineEmits<{ pick: [city: City] }>();

const keyword = ref("");
const cities = computed(() => (props.areas.provinces ?? []).flatMap((province) => province.cities ?? []));
const popular = computed(() => cities.value.filter((city) => matchesPopular(city.name)));
const matched = computed(() => cities.value.filter((city) => city.name.includes(keyword.value.trim())));
</script>

<style scoped>
.cities { display: grid; align-content: start; gap: 16px; max-height: min(440px, 62vh); padding: 16px; overflow-y: auto; }
.field { height: 42px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.popular { padding-bottom: 16px; border-bottom: 1px solid var(--line); }
section { display: grid; gap: 8px; }
h3 { font-size: 14px; }
</style>
