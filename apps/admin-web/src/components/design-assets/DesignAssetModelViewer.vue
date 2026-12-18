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

let errorSequence = 0;

function handleLoad() {
  errorSequence += 1;
  loaded.value = true;
  errorMessage.value = "";
}

async function handleError() {
  loaded.value = false;
  const seq = ++errorSequence;
  const targetUrl = props.src;
  errorMessage.value = "模型加载失败，正在诊断原因…";
  if (!targetUrl || typeof fetch !== "function") {
    errorMessage.value = "模型地址无效，请刷新预览链接。";
    return;
  }
  try {
    const res = await fetch(targetUrl, { method: "HEAD" });
    if (seq !== errorSequence) return;
    if (res.status === 403) {
      errorMessage.value = "模型链接无访问权限或签名已过期 (403)，请刷新预览链接或检查存储桶权限。";
    } else if (res.status === 404) {
      errorMessage.value = "模型文件不存在 (404)，请重新派生或重新上传源模型。";
    } else if (!res.ok) {
      errorMessage.value = `模型下载失败 (HTTP ${res.status})，请刷新预览链接后重试。`;
    } else {
      errorMessage.value = "模型文件已下载，但 GLB 解析失败或当前浏览器不支持 WebGL。";
    }
  } catch {
    if (seq !== errorSequence) return;
    errorMessage.value = "无法连接到模型地址（可能是网络异常或跨域 CORS 限制），请检查存储服务配置。";
  }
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
