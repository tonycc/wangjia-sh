<script setup lang="ts">
defineProps<{ sheetId?: string }>();
</script>

<template>
  <div class="quantity-route-placeholder content-panel">
    <h2>{{ sheetId ? "算量单详情" : "智能算量" }}</h2>
    <p>算量单的数据接入已就绪，列表、组件树与物料匹配交互将在下一步启用。</p>
  </div>
</template>

<style scoped>
.quantity-route-placeholder h2 { margin: 0 0 8px; }
.quantity-route-placeholder p { margin: 0; color: var(--color-text-secondary); }
</style>
