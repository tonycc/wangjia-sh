<template>
  <label class="stepper">
    <span>{{ label }}</span>
    <button type="button" :disabled="disabled || modelValue <= min" :aria-label="`减小${label}`" @click="set(modelValue - step)"><Icon name="minus" :size="16" /></button>
    <input :value="modelValue" type="number" inputmode="numeric" :min="min" :max="max" :disabled="disabled" :aria-label="label" @change="set(Number(($event.target as HTMLInputElement).value), $event.target as HTMLInputElement)" />
    <button type="button" :disabled="disabled || modelValue >= max" :aria-label="`增大${label}`" @click="set(modelValue + step)"><Icon name="plus" :size="16" /></button>
  </label>
</template>

<script setup lang="ts">
import { nextTick } from "vue";
import Icon from "../ui/Icon.vue";
const props = withDefaults(defineProps<{ label: string; modelValue: number; min?: number; max?: number; step?: number; disabled?: boolean }>(), { min: 0, max: 8000, step: 50 });
const emit = defineEmits<{ "update:modelValue": [value: number] }>();
async function set(value: number, input?: HTMLInputElement) {
  if (Number.isFinite(value)) emit("update:modelValue", Math.min(props.max, Math.max(props.min, Math.round(value))));
  // 数值被拒绝或取整后，输入框恢复为实际值。
  await nextTick();
  if (input) input.value = String(props.modelValue);
}
</script>

<style scoped>
.stepper { display: flex; align-items: center; gap: 4px; height: 38px; }
span { flex: 1; font-size: 14px; }
button { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 8px; background: var(--paper); }
button:hover:not(:disabled) { background: var(--line); }
input { width: 62px; height: 32px; border: 1px solid var(--line); border-radius: 8px; background: #fff; color: var(--ink); text-align: center; appearance: textfield; }
input::-webkit-inner-spin-button { appearance: none; }
@media (max-width: 767px) {
  .stepper { height: 48px; }
  button { width: 42px; height: 40px; }
  input { width: 78px; height: 40px; font-size: 16px; }
}
</style>
