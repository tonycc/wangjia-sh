<template>
  <svg class="plan-figure" :viewBox="model.viewBox" preserveAspectRatio="xMidYMid meet" role="img" :aria-label="label">
    <FloorPatterns />
    <g transform="scale(1,-1)">
      <path v-for="room in model.rooms" :key="room.id" :d="room.path" :fill="floorFill(room)" />
      <path
        v-for="wall in model.walls"
        :key="wall.id"
        :d="wall.path"
        :fill="wall.fill"
        :stroke="wall.lowWall ? '#8c887f' : undefined"
        :stroke-width="wall.lowWall ? 18 : undefined"
        :stroke-dasharray="wall.lowWall ? '90 60' : undefined"
      />
      <path v-for="opening in model.openings" :key="opening.id" :d="opening.clearPath" fill="#fffdf9" />
      <path v-for="opening in model.openings" :key="`l-${opening.id}`" :d="opening.lines.join('')" fill="none" stroke="#6f6a61" stroke-width="22" />
      <template v-for="opening in model.openings" :key="`s-${opening.id}`">
        <path v-if="opening.arcPath" :d="opening.arcPath" fill="none" stroke="#b9ae9e" stroke-width="16" />
        <path v-if="opening.leafPath" :d="opening.leafPath" fill="none" stroke="#6f6a61" stroke-width="30" />
      </template>
      <g class="figure-furniture" :class="{ shown: furnished }">
        <g v-for="item in model.furniture" :key="item.id" :transform="`translate(${item.x} ${item.y}) rotate(${item.rotation}) translate(${-item.width / 2} ${-item.depth / 2})`">
          <Shapes :shapes="item.shapes" :ink="item.ink" />
        </g>
      </g>
    </g>
  </svg>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { planCanvas } from "@tonycc/plan-editor-vue";
import type { PlanDocument } from "../api/client";
import FloorPatterns from "./FloorPatterns.vue";
import { floorFill } from "./floor";
import Shapes from "./Shapes.vue";

const props = withDefaults(defineProps<{ document: PlanDocument; label?: string; furnished?: boolean }>(), { label: "户型图", furnished: true });
const model = computed(() => {
  const canvas = planCanvas(props.document);
  // 列表图不需要画布四周的标注留白。
  const [x, y, width, height] = canvas.viewBox.split(" ").map(Number);
  return { ...canvas, viewBox: `${x + 550} ${y + 550} ${width - 1100} ${height - 1100}` };
});
</script>

<style scoped>
.figure-furniture { opacity: 0; transition: opacity 0.6s ease; }
.figure-furniture.shown { opacity: 1; }
</style>
