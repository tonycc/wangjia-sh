<script setup lang="ts">
import type { QuantitySyncFailure } from "../../api/quantity";

defineProps<{ failures: QuantitySyncFailure[]; canRetry: boolean }>();
const emit = defineEmits<{ retry: [failureId: string] }>();
</script>

<template>
  <section class="content-panel"><div class="heading"><div><h3>同步异常</h3><p>查看 SU 同步失败原因；仅可重试的临时异常可重新处理。</p></div></div>
    <ul><li v-for="failure in failures" :key="failure.id"><div><strong>{{ failure.error_code }}</strong><p>{{ failure.error_message }}</p></div><button v-if="canRetry && failure.retriable" @click="emit('retry', failure.id)">重试</button></li><li v-if="failures.length === 0" class="empty">暂无同步异常</li></ul>
  </section>
</template>

<style scoped>
h3, p { margin: 0; } .heading p, li p { color: var(--color-text-muted); } .heading { margin-bottom: 12px; } ul { margin: 0; padding: 0; list-style: none; } li { display: flex; justify-content: space-between; gap: 12px; padding: 10px 0; border-bottom: 1px solid var(--color-border); } button { border: 0; color: var(--color-primary); background: none; cursor: pointer; } .empty { justify-content: center; color: var(--color-text-muted); }
</style>
