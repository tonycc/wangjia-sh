<template>
  <div class="check">
    <div class="picture">
      <span class="hole" />
      <span class="piece" :style="{ left: `calc(${value}% * 0.82)` }" />
    </div>
    <input id="human-check" v-model.number="value" type="range" min="0" max="100" aria-label="拖动滑块，让拼图对齐" @change="finish" />
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
const emit = defineEmits<{ pass: [] }>();
const value = ref(0);
function finish() {
  if (Math.abs(value.value - 72) <= 4) emit("pass");
  else value.value = 0;
}
</script>

<style scoped>
.check { display: grid; gap: 16px; }
.picture { position: relative; height: 150px; overflow: hidden; border-radius: 10px; background: linear-gradient(160deg, #f2c49f, #d06e44 60%, #9c4522); }
.hole, .piece { position: absolute; top: 52px; width: 46px; height: 46px; border-radius: 8px; }
.hole { left: calc(72% * 0.82); background: rgba(44, 38, 32, 0.45); }
.piece { background: #f7e0cf; box-shadow: 0 3px 10px rgba(44, 38, 32, 0.4); }
input { width: 100%; height: 32px; accent-color: var(--brand); }
</style>
