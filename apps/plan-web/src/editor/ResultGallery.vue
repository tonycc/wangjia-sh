<template>
  <div class="gallery-shell">
    <div v-if="!succeededJobs.length" class="gallery-empty">
      <p>还没有生成效果图，在左侧对话中发送风格或想法即可开始。</p>
      <button type="button" class="btn primary" @click="$emit('backToStage')">回到 3D 取景</button>
    </div>

    <template v-else>
      <div class="gallery-toolbar">
        <div class="room-pills">
          <button
            type="button"
            class="pill"
            :class="{ active: roomFilter === 'all' }"
            @click="roomFilter = 'all'"
          >
            全部 ({{ succeededJobs.length }})
          </button>
          <button
            v-for="room in roomNames"
            :key="room"
            type="button"
            class="pill"
            :class="{ active: roomFilter === room }"
            @click="roomFilter = room"
          >
            {{ room }}
          </button>
        </div>
        <button
          v-if="activeJob"
          type="button"
          class="btn primary sm"
          @click="$emit('consult', activeJob)"
        >
          预约设计师出图
        </button>
      </div>

      <div v-if="activeJob" class="compare-stage">
        <div class="compare-frame-wrap">
          <div class="compare-frame">
            <img
              v-if="activeJob.result_image_url"
              :src="activeJob.result_image_url"
              alt="AI 效果图"
              class="frame-img"
            />
            <div
              v-if="showCompare && activeJob.base_image_url"
              class="frame-before"
              :style="{ clipPath: `inset(0 ${100 - sliderPos}% 0 0)` }"
            >
              <img :src="activeJob.base_image_url" alt="3D 原视角底图" class="frame-img" />
            </div>
            <input
              v-if="showCompare && activeJob.base_image_url"
              v-model.number="sliderPos"
              type="range"
              min="0"
              max="100"
              class="compare-slider"
              aria-label="原视角与效果图对比"
            />
            <span class="aigc-badge">AI 生成效果图，仅供参考</span>
          </div>
        </div>

        <div class="active-bar">
          <div class="version-pills">
            <button
              v-for="ver in versionChain"
              :key="ver.id"
              type="button"
              class="pill sm"
              :class="{ active: ver.id === activeJob.id }"
              @click="$emit('select', ver.id)"
            >
              v{{ ver.version ?? 1 }}
            </button>
          </div>
          <div class="active-actions">
            <label v-if="activeJob.base_image_url" class="compare-toggle">
              <input v-model="showCompare" type="checkbox" />
              <span>对比 3D 原视角</span>
            </label>
            <button type="button" class="btn sm" @click="$emit('refine', activeJob)">
              基于此图微调
            </button>
          </div>
        </div>
      </div>

      <div class="filmstrip">
        <button
          v-for="item in filteredJobs"
          :key="item.id"
          type="button"
          class="thumb"
          :class="{ active: item.id === activeJob?.id }"
          @click="$emit('select', item.id)"
        >
          <img v-if="item.result_image_url" :src="item.result_image_url" :alt="item.room_label || '效果图'" />
          <span>{{ item.room_label || "空间" }} · v{{ item.version ?? 1 }}</span>
        </button>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { RenderJobListItem } from "../api/client";

const props = defineProps<{
  jobs: RenderJobListItem[];
  selectedId: string | null;
}>();

defineEmits<{
  select: [id: string];
  refine: [job: RenderJobListItem];
  consult: [job: RenderJobListItem];
  backToStage: [];
}>();

const roomFilter = ref("all");
const showCompare = ref(false);
const sliderPos = ref(50);

const succeededJobs = computed(() =>
  props.jobs.filter((job) => job.status === "SUCCEEDED" && job.result_image_url),
);

const roomNames = computed(() =>
  [...new Set(succeededJobs.value.map((job) => job.room_label || "空间"))],
);

const filteredJobs = computed(() =>
  roomFilter.value === "all"
    ? succeededJobs.value
    : succeededJobs.value.filter((job) => (job.room_label || "空间") === roomFilter.value),
);

const activeJob = computed(() => {
  if (props.selectedId) {
    const match = filteredJobs.value.find((j) => j.id === props.selectedId);
    if (match) return match;
  }
  return filteredJobs.value[0] ?? null;
});

const versionChain = computed(() => {
  if (!activeJob.value) return [];
  const rootId = activeJob.value.root_job_id || activeJob.value.id;
  return succeededJobs.value
    .filter((j) => (j.root_job_id || j.id) === rootId)
    .sort((a, b) => (a.version ?? 1) - (b.version ?? 1));
});
</script>

<style scoped>
.gallery-shell {
  display: flex;
  flex-direction: column;
  gap: 10px;
  height: 100%;
  min-height: 0;
  padding: 12px 14px;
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

.gallery-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex: none;
}

.room-pills {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}

.room-pills::-webkit-scrollbar {
  display: none;
}

.version-pills,
.active-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.pill {
  flex: none;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  font-size: 13px;
  cursor: pointer;
}

.pill.active {
  border-color: var(--accent, #b5542c);
  background: var(--accent, #b5542c);
  color: #fff;
}

.pill.sm {
  padding: 3px 10px;
  font-size: 12px;
}

.compare-stage {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  gap: 8px;
  overflow: hidden;
}

.compare-frame-wrap {
  flex: 1;
  min-height: 0;
  display: grid;
  place-items: center;
  overflow: hidden;
  container-type: size;
}

.compare-frame {
  position: relative;
  width: min(100cqw, calc(100cqh * 4 / 3));
  height: min(100cqh, calc(100cqw * 3 / 4));
  border-radius: 12px;
  overflow: hidden;
  background: #1f1b18;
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

.compare-slider {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  margin: 0;
  opacity: 0;
  cursor: ew-resize;
}

.aigc-badge {
  position: absolute;
  right: 10px;
  bottom: 10px;
  padding: 3px 8px;
  border-radius: 6px;
  background: rgba(20, 18, 16, 0.62);
  color: #fff;
  font-size: 11px;
  pointer-events: none;
}

.active-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex: none;
  flex-wrap: wrap;
}

.compare-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  cursor: pointer;
}

.filmstrip {
  display: flex;
  flex: none;
  gap: 8px;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 2px;
}

.thumb {
  flex: none;
  width: 96px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 4px;
  border-radius: 8px;
  border: 2px solid transparent;
  background: #fff;
  cursor: pointer;
  text-align: left;
}

.thumb.active {
  border-color: var(--accent, #b5542c);
}

.thumb img {
  width: 100%;
  aspect-ratio: 4 / 3;
  object-fit: cover;
  border-radius: 5px;
}

.thumb span {
  font-size: 11px;
  color: var(--ink-2, #4d463e);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.btn.sm {
  padding: 6px 12px;
  font-size: 13px;
}
</style>
