<template>
  <div class="modal-back" @pointerdown.self="$emit('close')">
    <section ref="box" class="modal" role="dialog" aria-modal="true" :aria-label="title" :style="{ maxWidth: `${width}px` }" tabindex="-1" @keydown.esc.stop="$emit('close')">
      <header>
        <h2>{{ title }}</h2>
        <button v-if="closable" class="icon-btn" aria-label="关闭" @click="$emit('close')"><Icon name="close" /></button>
      </header>
      <slot />
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import Icon from "./Icon.vue";
withDefaults(defineProps<{ title: string; width?: number; closable?: boolean }>(), { width: 420, closable: true });
defineEmits<{ close: [] }>();
const box = ref<HTMLElement | null>(null);
onMounted(() => (box.value?.querySelector<HTMLElement>("input:not([type=checkbox])") ?? box.value)?.focus());
</script>

<style scoped>
.modal-back { position: fixed; inset: 0; z-index: 50; display: grid; place-items: center; padding: 16px; background: rgba(44, 38, 32, 0.45); }
.modal { width: 100%; max-height: calc(100% - 16px); overflow: auto; padding: 24px; background: #fff; border-radius: 16px; box-shadow: 0 24px 60px rgba(44, 38, 32, 0.25); outline: none; }
header { display: flex; align-items: center; justify-content: space-between; min-height: 32px; margin-bottom: 16px; }
h2 { font-size: 19px; }
@media (max-width: 767px) {
  .modal-back { place-items: end center; padding: 0; }
  .modal { border-radius: 18px 18px 0 0; padding-bottom: max(24px, env(safe-area-inset-bottom)); }
}
</style>
