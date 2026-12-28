<template>
  <div class="gallery-shell">
    <div v-if="!succeededJobs.length" class="gallery-empty">
      <p>还没有生成效果图，在左侧对话中发送风格或想法即可开始。</p>
      <button type="button" class="btn primary sm" @click="$emit('backToStage')">回到 3D 取景</button>
    </div>

    <div v-else-if="activeJob" class="gallery-stage-wrap">
      <div class="gallery-card">
        <div class="compare-frame">
          <img
            v-if="activeJob.result_image_url"
            :src="activeJob.result_image_url"
            alt="AI 效果图"
            class="frame-img"
          />
          <div
            v-if="showCompare && compareSourceUrl"
            class="frame-before"
            :style="{ clipPath: `inset(0 ${100 - sliderPos}% 0 0)` }"
          >
            <img :src="compareSourceUrl" alt="3D 原视角" class="frame-img" />
          </div>

          <button
            v-if="!showCompare && filteredJobs.length > 1"
            type="button"
            class="nav-arrow nav-prev"
            aria-label="上一张效果图"
            @click="stepJob(-1)"
          >
            ‹
          </button>
          <button
            v-if="!showCompare && filteredJobs.length > 1"
            type="button"
            class="nav-arrow nav-next"
            aria-label="下一张效果图"
            @click="stepJob(1)"
          >
            ›
          </button>

          <div v-if="showCompare && compareSourceUrl" class="compare-overlay" aria-hidden="true">
            <span class="compare-tag tag-left">3D 原视角</span>
            <span class="compare-tag tag-right">AI 效果图</span>
            <div class="compare-divider" :style="{ left: `${sliderPos}%` }">
              <div class="compare-handle">⇆</div>
            </div>
          </div>

          <input
            v-if="showCompare && compareSourceUrl"
            v-model.number="sliderPos"
            type="range"
            min="0"
            max="100"
            class="compare-slider"
            aria-label="原视角与效果图对比"
          />
        </div>

        <div class="card-footer">
          <div class="footer-left">
            <div v-if="filteredJobs.length > 1" class="pager" role="group" aria-label="切换效果图">
              <button
                type="button"
                class="pager-btn"
                aria-label="上一张效果图"
                @click="stepJob(-1)"
              >
                ‹
              </button>
              <span class="pager-count">{{ activeIndex + 1 }} / {{ filteredJobs.length }}</span>
              <button
                type="button"
                class="pager-btn"
                aria-label="下一张效果图"
                @click="stepJob(1)"
              >
                ›
              </button>
            </div>
            <span class="meta-caption">
              {{ activeJob.room_label || "空间" }} · v{{ activeJob.version ?? 1 }} · AI 生成效果图，仅供参考
            </span>
          </div>

          <div class="footer-actions">
            <button
              v-if="compareSourceUrl"
              type="button"
              class="btn sm toggle-btn"
              :class="{ active: showCompare }"
              @click="showCompare = !showCompare"
            >
              <span>◧</span>
              <span>对比 3D</span>
            </button>
            <button type="button" class="btn sm" @click="$emit('refine', activeJob)">
              基于此图微调
            </button>
            <a
              v-if="activeJob.result_image_url"
              :href="activeJob.result_image_url"
              :download="downloadName"
              target="_blank"
              rel="noopener"
              class="btn sm download-link"
              title="下载高清原图"
            >
              下载
            </a>
            <button
              type="button"
              class="btn primary sm"
              @click="$emit('consult', activeJob)"
            >
              预约设计师
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { RenderJobListItem } from "../api/client";

const props = withDefaults(
  defineProps<{
    jobs: RenderJobListItem[];
    selectedId: string | null;
    roomFilter?: string;
  }>(),
  { roomFilter: "all" },
);

const emit = defineEmits<{
  select: [id: string];
  refine: [job: RenderJobListItem];
  consult: [job: RenderJobListItem];
  backToStage: [];
}>();

const showCompare = ref(false);
const sliderPos = ref(50);

const succeededJobs = computed(() =>
  props.jobs.filter((job) => job.status === "SUCCEEDED" && job.result_image_url),
);

const filteredJobs = computed(() =>
  props.roomFilter === "all"
    ? succeededJobs.value
    : succeededJobs.value.filter((job) => (job.room_label || "空间") === props.roomFilter),
);

const activeJob = computed(() => {
  if (props.selectedId) {
    const match = filteredJobs.value.find((j) => j.id === props.selectedId);
    if (match) return match;
  }
  return filteredJobs.value[0] ?? null;
});

const activeIndex = computed(() => {
  if (!activeJob.value) return 0;
  const idx = filteredJobs.value.findIndex((j) => j.id === activeJob.value?.id);
  return idx >= 0 ? idx : 0;
});

/** 「对比 3D」优先展示 3D 实时取景原图，历史老任务自动回退至 base_image_url。 */
const compareSourceUrl = computed(
  () => activeJob.value?.preview_image_url || activeJob.value?.base_image_url || null,
);

const downloadName = computed(() => {
  const job = activeJob.value;
  if (!job) return "render.jpg";
  const room = (job.room_label || "空间").replace(/[^\w\u4e00-\u9fa5-]+/g, "_");
  return `${room}-v${job.version ?? 1}.jpg`;
});

function stepJob(delta: number) {
  const list = filteredJobs.value;
  if (list.length < 2 || !activeJob.value) return;
  const idx = list.findIndex((j) => j.id === activeJob.value?.id);
  const next = list[(idx + delta + list.length) % list.length];
  emit("select", next.id);
}
</script>

<style scoped>
.gallery-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  padding: 12px;
  overflow: hidden;
}

.gallery-empty {
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 12px;
  flex: 1;
  color: var(--ink-3, #6f675d);
  text-align: center;
}

.gallery-stage-wrap {
  flex: 1;
  min-height: 0;
  width: 100%;
  display: grid;
  place-items: center;
  overflow: hidden;
  container-type: size;
}

.gallery-card {
  width: min(100cqw, calc((100cqh - 52px) * 4 / 3));
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  box-shadow: 0 8px 28px rgba(44, 38, 32, 0.08);
  overflow: hidden;
}

.compare-frame {
  position: relative;
  width: 100%;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  background: #1f1b18;
  user-select: none;
}

.frame-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.frame-before {
  position: absolute;
  inset: 0;
}

.nav-arrow {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  z-index: 4;
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: 50%;
  background: rgba(20, 18, 16, 0.36);
  color: #fff;
  font-size: 20px;
  line-height: 1;
  display: grid;
  place-items: center;
  cursor: pointer;
  opacity: 0.72;
  transition: opacity 0.15s, background-color 0.15s;
}

.compare-frame:hover .nav-arrow,
.nav-arrow:focus-visible {
  opacity: 1;
}

.nav-arrow:hover {
  background: rgba(20, 18, 16, 0.65);
}

.nav-prev {
  left: 12px;
}

.nav-next {
  right: 12px;
}

.compare-overlay {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 3;
}

.compare-tag {
  position: absolute;
  top: 12px;
  padding: 4px 10px;
  border-radius: 6px;
  background: rgba(20, 18, 16, 0.58);
  color: #fff;
  font-size: 12px;
}

.tag-left {
  left: 12px;
}

.tag-right {
  right: 12px;
}

.compare-divider {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 2px;
  background: #fff;
  transform: translateX(-1px);
  box-shadow: 0 0 8px rgba(0, 0, 0, 0.45);
}

.compare-handle {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: #fff;
  color: var(--ink, #2c2620);
  font-size: 13px;
  font-weight: 700;
  display: grid;
  place-items: center;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.3);
}

.compare-slider {
  position: absolute;
  inset: 0;
  z-index: 5;
  width: 100%;
  height: 100%;
  margin: 0;
  opacity: 0;
  cursor: ew-resize;
}

.card-footer {
  height: 52px;
  padding: 0 14px;
  border-top: 1px solid #efe9df;
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex: none;
}

.footer-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.pager {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex: none;
  padding: 2px;
  border-radius: 8px;
  border: 1px solid var(--line, #e4ddd2);
  background: var(--paper-2, #f5f1ea);
}

.pager-btn {
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ink, #2c2620);
  font-size: 16px;
  line-height: 1;
  display: grid;
  place-items: center;
  cursor: pointer;
}

.pager-btn:hover {
  background: #fff;
}

.pager-count {
  min-width: 36px;
  text-align: center;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2, #4d463e);
  font-variant-numeric: tabular-nums;
}

.meta-caption {
  font-size: 12px;
  color: #8a8177;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.footer-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}

.btn.sm {
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  font-size: 13px;
}

.toggle-btn.active {
  border-color: var(--accent, #b5542c);
  background: #fdf3ec;
  color: var(--accent, #b5542c);
}

.download-link {
  text-decoration: none;
}
</style>
