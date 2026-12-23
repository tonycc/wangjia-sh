<template>
  <img v-if="src && src !== failed" :src="src" :alt="alt" loading="lazy" referrerpolicy="no-referrer" @error="failed = src" />
  <div v-else />
</template>

<script setup lang="ts">
import { ref } from "vue";

defineProps<{ src?: string | null; alt: string }>();
/** 上游图片可能已失效。 */
const failed = ref("");
</script>
