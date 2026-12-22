<template>
  <div class="tools">
    <div class="chips">
      <button v-for="type in WALL_TYPES" :key="type.value" class="chip" :class="{ on: pen.structure === type.value }" @click="pen = { ...pen, structure: type.value }">{{ type.label }}</button>
    </div>
    <div v-if="pen.structure !== 'virtual'" class="chips">
      <button v-for="thickness in WALL_THICKNESS" :key="thickness" class="chip" :class="{ on: pen.thickness === thickness }" @click="pen = { ...pen, thickness }">{{ thickness }} mm</button>
    </div>
    <button class="btn wide" :class="{ primary: !drawing }" @click="$emit('toggle')"><Icon :name="drawing ? 'close' : 'pen'" :size="18" />{{ drawing ? "停止画墙" : "画墙" }}</button>
  </div>
</template>

<script setup lang="ts">
import Icon from "../ui/Icon.vue";
import { WALL_THICKNESS, WALL_TYPES, type WallPen } from "./types";
const pen = defineModel<WallPen>({ required: true });
defineProps<{ drawing: boolean }>();
defineEmits<{ toggle: [] }>();
</script>

<style scoped>
.tools { display: grid; gap: 12px; padding: 0 16px 16px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
@media (max-width: 767px) { .chip { height: 38px; padding: 0 15px; border-radius: 19px; } }
</style>
