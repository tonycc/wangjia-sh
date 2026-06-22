<script setup lang="ts">
import type { QuantityFace } from "../../api/quantity";

defineProps<{ faces: QuantityFace[]; selectedComponentId: string | null }>();
</script>

<template>
  <section class="content-panel"><div class="heading"><div><h3>面级明细</h3><p>来自 SU 模型的面面积与材质标签。</p></div></div>
    <table><thead><tr><th>面编码</th><th>材料标签</th><th>面积（㎡）</th></tr></thead><tbody><tr v-for="face in faces.filter((item) => !selectedComponentId || item.component_id === selectedComponentId)" :key="face.id"><td>{{ face.code }}</td><td>{{ face.material_tag }}</td><td>{{ face.area_m2 }}</td></tr><tr v-if="faces.length === 0"><td colspan="3" class="empty">暂无面级数据</td></tr></tbody></table>
  </section>
</template>

<style scoped>
h3, p { margin: 0; } p { color: var(--color-text-muted); } .heading { margin-bottom: 12px; } table { width: 100%; border-collapse: collapse; } th, td { padding: 10px; border-bottom: 1px solid var(--color-border); text-align: left; } th { color: var(--color-text-secondary); background: #f8fafc; } .empty { color: var(--color-text-muted); text-align: center; }
</style>
