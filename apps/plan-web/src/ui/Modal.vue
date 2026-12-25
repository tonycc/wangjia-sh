<template>
  <div class="modal-back" @pointerdown.self="$emit('close')">
    <section ref="box" class="modal" role="dialog" aria-modal="true" :aria-label="title" :style="{ maxWidth: `${width}px` }" tabindex="-1" @keydown.esc.stop="$emit('close')">
      <header>
        <div class="heading">
          <h2>{{ title }}</h2>
          <p v-if="subtitle" class="subtitle">{{ subtitle }}</p>
        </div>
        <button v-if="closable" class="icon-btn close-btn" aria-label="关闭" @click="$emit('close')"><Icon name="close" /></button>
      </header>
      <slot />
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import Icon from "./Icon.vue";
withDefaults(defineProps<{ title: string; subtitle?: string; width?: number; closable?: boolean }>(), { subtitle: "", width: 420, closable: true });
defineEmits<{ close: [] }>();
const box = ref<HTMLElement | null>(null);
onMounted(() => (box.value?.querySelector<HTMLElement>("input:not([type=checkbox])") ?? box.value)?.focus());
</script>

<style scoped>
.modal-back {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: grid;
  place-items: center;
  padding: 16px;
  background: rgba(44, 38, 32, 0.42);
  backdrop-filter: blur(6px);
  -webkit-backdrop-filter: blur(6px);
  animation: modal-fade 0.18s ease-out;
}
.modal {
  width: 100%;
  max-height: calc(100% - 16px);
  overflow: auto;
  padding: 28px 28px 26px;
  background: #fff;
  border: 1px solid rgba(232, 223, 208, 0.85);
  border-radius: 20px;
  box-shadow: 0 24px 64px rgba(44, 38, 32, 0.22), 0 4px 16px rgba(44, 38, 32, 0.08);
  outline: none;
  animation: modal-pop 0.22s cubic-bezier(0.22, 1, 0.36, 1);
}
header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 22px;
}
.heading {
  display: grid;
  gap: 6px;
}
h2 {
  font-size: 21px;
  letter-spacing: -0.01em;
}
.subtitle {
  color: var(--muted);
  font-size: 13px;
  line-height: 1.45;
}
.close-btn {
  margin: -4px -6px 0 0;
  border-radius: 50%;
  color: var(--muted);
  transition: background-color 0.15s, color 0.15s;
}
.close-btn:hover:not(:disabled) {
  background: var(--paper);
  color: var(--ink);
}
@keyframes modal-fade {
  from { opacity: 0; }
}
@keyframes modal-pop {
  from { opacity: 0; transform: translateY(8px) scale(0.98); }
}
@media (max-width: 767px) {
  .modal-back { place-items: end center; padding: 0; }
  .modal {
    padding: 24px 20px max(24px, env(safe-area-inset-bottom));
    border-width: 1px 0 0;
    border-radius: 22px 22px 0 0;
    animation-name: modal-sheet;
  }
}
@keyframes modal-sheet {
  from { opacity: 0; transform: translateY(20px); }
}
</style>
