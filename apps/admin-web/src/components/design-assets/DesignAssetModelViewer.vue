<template>
  <div class="model-viewer-shell" :aria-busy="!loaded">
    <div v-if="!loaded && !errorMessage" class="model-viewer-loading" aria-live="polite">
      {{ viewerReady ? "正在加载 3D 模型…" : "正在准备 3D 预览器…" }}
    </div>

    <component
      :is="'model-viewer'"
      v-if="viewerReady"
      class="model-viewer-canvas"
      :src="src"
      :alt="alt"
      camera-controls
      touch-action="pan-y"
      shadow-intensity="0.7"
      environment-image="neutral"
      interaction-prompt="auto"
      loading="eager"
      reveal="auto"
      @load="handleLoad"
      @error="handleError"
    />

    <div v-if="errorMessage" class="model-viewer-error" role="alert">
      <strong>3D 预览加载失败</strong>
      <span>{{ errorMessage }}</span>
      <el-button size="small" @click="emit('refresh')">刷新预览链接</el-button>
    </div>

    <p v-if="loaded && !errorMessage" class="model-viewer-hint">
      拖动旋转 · 滚轮缩放 · 双击恢复视角
    </p>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from "vue";

defineOptions({ name: "DesignAssetModelViewer" });

const props = defineProps<{
  src: string;
  alt: string;
}>();

const emit = defineEmits<{
  refresh: [];
}>();

const viewerReady = ref(false);
const loaded = ref(false);
const errorMessage = ref("");

watch(
  () => props.src,
  () => {
    loaded.value = false;
    errorMessage.value = "";
  },
);

onMounted(async () => {
  try {
    if (!window.customElements.get("model-viewer")) {
      await import("@google/model-viewer");
    }
    viewerReady.value = true;
  } catch {
    errorMessage.value = "浏览器无法启动 WebGL 预览器，请刷新页面或更换浏览器。";
  }
});

function handleLoad() {
  loaded.value = true;
  errorMessage.value = "";
}

function handleError() {
  loaded.value = false;
  errorMessage.value = "模型地址可能已过期，或当前浏览器不支持该 GLB。";
}
</script>

<style scoped>
.model-viewer-shell {
  position: relative;
  display: grid;
  min-height: 460px;
  overflow: hidden;
  background: var(--color-bg-page);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.model-viewer-canvas {
  width: 100%;
  height: 460px;
  background: var(--color-bg-page);
}

.model-viewer-loading,
.model-viewer-error {
  position: absolute;
  z-index: 1;
  inset: 0;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: calc(var(--spacing-card) / 2);
  padding: var(--spacing-card);
  color: var(--color-text-secondary);
  text-align: center;
  background: var(--color-bg-page);
}

.model-viewer-error strong {
  color: var(--color-text-heading);
}

.model-viewer-hint {
  position: absolute;
  right: var(--spacing-card);
  bottom: var(--spacing-card);
  margin: 0;
  padding: calc(var(--spacing-card) / 2) var(--spacing-card);
  color: var(--color-text-secondary);
  font-size: var(--font-size-caption);
  background: var(--color-bg-base);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
}
</style>
