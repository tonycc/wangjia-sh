<template>
  <template v-for="shape in shapes" :key="shape.key">
    <rect v-if="shape.kind === 'rect'" :x="shape.x" :y="shape.y" :width="shape.width" :height="shape.height" :rx="shape.rx" :ry="shape.rx" :fill="shape.fill" :stroke="ink" :stroke-width="shape.strokeWidth" />
    <line v-else-if="shape.kind === 'line'" :x1="shape.x1" :y1="shape.y1" :x2="shape.x2" :y2="shape.y2" :stroke="ink" :stroke-width="shape.strokeWidth" />
    <circle v-else-if="shape.kind === 'circle'" :cx="shape.cx" :cy="shape.cy" :r="shape.r" :fill="shape.fill" :stroke="ink" :stroke-width="shape.strokeWidth" />
    <ellipse v-else-if="shape.kind === 'ellipse'" :cx="shape.cx" :cy="shape.cy" :rx="shape.rx" :ry="shape.ry" :fill="shape.fill" :stroke="ink" :stroke-width="shape.strokeWidth" />
    <polygon v-else-if="shape.kind === 'polyline' && shape.closed" :points="shape.points" :fill="shape.fill" :stroke="ink" :stroke-width="shape.strokeWidth" />
    <polyline v-else-if="shape.kind === 'polyline'" :points="shape.points" fill="none" :stroke="ink" :stroke-width="shape.strokeWidth" />
  </template>
</template>

<script setup lang="ts">
import type { FurnitureSvgNode } from "@tonycc/plan-editor";
defineProps<{ shapes: FurnitureSvgNode[]; ink: string }>();
</script>
