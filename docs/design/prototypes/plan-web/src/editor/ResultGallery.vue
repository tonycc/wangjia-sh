<template>
  <section class="gallery-space" :class="{ phone, embedded }">
    <!-- 空态 -->
    <div v-if="!succeededJobs.length" class="empty-hall">
      <div class="empty-icon"><Icon name="gallery" :size="32" /></div>
      <h3>还没有效果图成果</h3>
      <p>在左侧与 AI 对话，或切到「3D 实时取景」选好角度即可生成</p>
      <button class="btn primary small" @click="$emit('go-create')">
        <Icon name="camera" :size="15" />去 3D 实时取景
      </button>
    </div>

    <!-- 成果展示舞台 -->
    <template v-else>
      <div class="hall-top">
        <div class="room-filters" role="tablist" aria-label="按空间筛选成果">
          <button class="chip" :class="{ on: activeRoom === 'all' }" @click="activeRoom = 'all'">
            全部 ({{ succeededJobs.length }})
          </button>
          <button
            v-for="room in roomGroups"
            :key="room"
            class="chip"
            :class="{ on: activeRoom === room }"
            @click="activeRoom = room"
          >
            {{ room }}
          </button>
        </div>

        <!-- 版本演进胶囊（同一视角多轮对话微调时出现） -->
        <div v-if="versionChain.length > 1" class="version-bar" aria-label="版本切换">
          <button
            v-for="ver in versionChain"
            :key="ver.id"
            class="ver-chip"
            :class="{ on: ver.id === currentJob?.id }"
            :title="ver.userPrompt || '首次生成'"
            @click="selectJob(ver)"
          >
            v{{ ver.version }}
          </button>
        </div>
      </div>

      <!-- 主画幅沉浸展台 -->
      <div class="showcase-col">
        <div v-if="currentJob" class="canvas-stage">
          <div class="frame-4x3">
            <img :src="currentJob.resultImageUrl!" class="stage-img" :alt="currentJob.focalLabel" />
            <div
              v-if="comparing"
              class="base-layer"
              :style="{ clipPath: `inset(0 ${100 - comparePercent}% 0 0)` }"
            >
              <img :src="currentJob.baseImageUrl" class="stage-img" alt="3D 原底图" />
              <span class="side-pill left">3D 原底图</span>
            </div>
            <span v-if="comparing" class="side-pill right">AI 效果图</span>
            <div v-if="comparing" class="divider" :style="{ left: `${comparePercent}%` }">
              <span class="handle"><Icon name="compare" :size="14" /></span>
            </div>
            <input
              v-if="comparing"
              v-model.number="comparePercent"
              type="range"
              min="6"
              max="94"
              class="slider-hit"
              aria-label="左右拖动对比 3D 原底图与效果图"
            />

            <div class="stage-bar-top">
              <span class="tag-dark">
                {{ currentJob.focalLabel }} · {{ currentJob.styleName }} · v{{ currentJob.version }}
              </span>
              <button class="glass-btn" :class="{ on: comparing }" @click="comparing = !comparing">
                <Icon name="compare" :size="15" />{{ comparing ? "退出对比" : "对比 3D" }}
              </button>
            </div>

            <div class="stage-bar-bottom">
              <span class="meta-dark">
                AI 生成效果图，仅供参考 · {{ currentJob.width }}×{{ currentJob.height }}
              </span>
              <div class="stage-bottom-actions">
                <button v-if="phone" class="glass-btn" @click="$emit('refine', currentJob)">
                  <Icon name="spark" :size="14" />微调
                </button>
                <button class="btn primary small" @click="$emit('consult', currentJob)">
                  <Icon name="phone" :size="14" />预约按此深化
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- 当前轮次微调摘要 + 底部胶片缩略条 -->
        <div v-if="currentJob?.userPrompt" class="caption-bar">
          <span>{{ timeText(currentJob.createdAt) }}</span>
          <strong>“{{ currentJob.userPrompt }}”</strong>
        </div>

        <div class="filmstrip" role="listbox" aria-label="效果图列表">
          <button
            v-for="job in filteredJobs"
            :key="job.id"
            class="film-card"
            :class="{ on: currentJob?.id === job.id }"
            @click="selectJob(job)"
          >
            <img :src="job.resultImageUrl!" :alt="job.focalLabel" />
            <span class="film-ver">v{{ job.version }}</span>
            <span class="film-cap">{{ job.focalLabel }}</span>
          </button>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { timeText } from "../app";
import type { RenderJobRecord } from "../server";
import Icon from "../ui/Icon.vue";

const props = defineProps<{
  jobs: RenderJobRecord[];
  selectedId: string | null;
  phone: boolean;
  embedded?: boolean;
}>();
const emit = defineEmits<{
  select: [id: string];
  refine: [job: RenderJobRecord];
  consult: [job: RenderJobRecord];
  "go-create": [];
}>();

const activeRoom = ref("all");
const comparing = ref(false);
const comparePercent = ref(50);

const succeededJobs = computed(() =>
  props.jobs.filter((job) => job.status === "SUCCEEDED" && Boolean(job.resultImageUrl)),
);
const roomGroups = computed(() => [...new Set(succeededJobs.value.map((job) => job.roomName))]);
const filteredJobs = computed(() =>
  activeRoom.value === "all"
    ? succeededJobs.value
    : succeededJobs.value.filter((job) => job.roomName === activeRoom.value),
);

const currentJob = computed(() => {
  const byProp = filteredJobs.value.find((job) => job.id === props.selectedId);
  return byProp ?? filteredJobs.value[0] ?? null;
});

const versionChain = computed(() => {
  const cur = currentJob.value;
  if (!cur) return [];
  return succeededJobs.value
    .filter((job) => job.rootJobId === cur.rootJobId)
    .sort((a, b) => a.version - b.version);
});

function selectJob(job: RenderJobRecord) {
  comparing.value = false;
  emit("select", job.id);
}

watch(activeRoom, () => {
  comparing.value = false;
  const first = filteredJobs.value[0];
  if (first) emit("select", first.id);
});
</script>

<style scoped>
.gallery-space { display: flex; flex: 1; flex-direction: column; min-height: 0; background: #1e1a16; color: #fff; }
.empty-hall { display: flex; flex: 1; flex-direction: column; align-items: center; justify-content: center; gap: 12px; padding: 32px; text-align: center; background: #ede6da; color: var(--ink); }
.empty-icon { display: grid; place-items: center; width: 62px; height: 62px; border-radius: 18px; background: #fff; color: var(--brand); box-shadow: 0 8px 22px rgba(44, 38, 32, 0.08); }
.empty-hall p { max-width: 300px; color: var(--muted); font-size: 13px; }

.hall-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 10px 16px; background: #26211c; border-bottom: 1px solid rgba(255, 255, 255, 0.08); flex: none; }
.room-filters { display: flex; gap: 6px; overflow-x: auto; }
.room-filters::-webkit-scrollbar { display: none; }
.room-filters .chip { height: 28px; padding: 0 11px; font-size: 12px; background: rgba(255, 255, 255, 0.08); border-color: rgba(255, 255, 255, 0.14); color: rgba(255, 255, 255, 0.85); }
.room-filters .chip:hover { border-color: rgba(255, 255, 255, 0.35); }
.room-filters .chip.on { background: var(--brand); border-color: var(--brand); color: #fff; }

.version-bar { display: flex; gap: 4px; flex: none; }
.ver-chip { height: 26px; padding: 0 9px; border-radius: 7px; border: 1px solid rgba(255, 255, 255, 0.18); background: rgba(255, 255, 255, 0.06); color: rgba(255, 255, 255, 0.78); font-size: 12px; font-weight: 600; }
.ver-chip.on { border-color: var(--accent); background: var(--accent); color: #fff; }

.showcase-col { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; }
.canvas-stage { display: flex; flex: 1; align-items: center; justify-content: center; min-height: 0; padding: 14px 18px 10px; }
.frame-4x3 { position: relative; width: min(100%, calc((100vh - 255px) * 4 / 3)); aspect-ratio: 4 / 3; max-height: 100%; border-radius: 12px; overflow: hidden; background: #14110e; box-shadow: 0 16px 42px rgba(0, 0, 0, 0.42); }
.stage-img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; display: block; }
.base-layer { position: absolute; inset: 0; pointer-events: none; }
.side-pill { position: absolute; top: 52px; padding: 3px 9px; border-radius: 6px; background: rgba(20, 17, 14, 0.65); color: #fff; font-size: 12px; pointer-events: none; }
.side-pill.left { left: 12px; }
.side-pill.right { right: 12px; }
.divider { position: absolute; top: 0; bottom: 0; width: 2px; background: #fff; pointer-events: none; }
.handle { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: #fff; color: var(--ink); box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35); }
.slider-hit { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: ew-resize; }

.stage-bar-top { position: absolute; top: 10px; left: 10px; right: 10px; z-index: 3; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.tag-dark { padding: 4px 11px; border-radius: 99px; background: rgba(20, 17, 14, 0.64); color: #fff; font-size: 12px; font-weight: 550; backdrop-filter: blur(6px); }
.glass-btn { display: inline-flex; align-items: center; gap: 5px; height: 30px; padding: 0 11px; border-radius: 99px; background: rgba(255, 255, 255, 0.92); color: var(--ink); font-size: 12px; font-weight: 550; }
.glass-btn.on { background: var(--brand); color: #fff; }
.stage-bar-bottom { position: absolute; left: 10px; right: 10px; bottom: 10px; z-index: 3; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.meta-dark { padding: 4px 9px; border-radius: 7px; background: rgba(20, 17, 14, 0.56); color: rgba(255, 255, 255, 0.86); font-size: 11px; }
.stage-bottom-actions { display: flex; align-items: center; gap: 6px; }

.caption-bar { display: flex; align-items: center; gap: 8px; padding: 0 18px 8px; font-size: 12px; color: rgba(255, 255, 255, 0.65); }
.caption-bar strong { font-weight: 500; color: rgba(255, 255, 255, 0.92); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.filmstrip { display: flex; flex: none; gap: 8px; padding: 10px 16px 12px; overflow-x: auto; background: #161310; border-top: 1px solid rgba(255, 255, 255, 0.08); }
.filmstrip::-webkit-scrollbar { height: 5px; }
.filmstrip::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, 0.22); border-radius: 99px; }
.film-card { position: relative; flex: none; width: 104px; aspect-ratio: 4 / 3; border-radius: 8px; overflow: hidden; border: 2px solid transparent; opacity: 0.66; transition: opacity 0.15s, border-color 0.15s, transform 0.15s; }
.film-card:hover { opacity: 0.92; }
.film-card.on { opacity: 1; border-color: var(--accent); transform: translateY(-2px); }
.film-card img { width: 100%; height: 100%; object-fit: cover; display: block; }
.film-ver { position: absolute; top: 4px; right: 4px; padding: 1px 5px; border-radius: 5px; background: rgba(20, 17, 14, 0.74); color: #fff; font-size: 10px; font-weight: 600; }
.film-cap { position: absolute; left: 0; right: 0; bottom: 0; padding: 2px 5px; background: linear-gradient(transparent, rgba(20, 17, 14, 0.84)); color: #fff; font-size: 10px; text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* 手机端布局 */
.gallery-space.phone .hall-top { padding: 8px 12px; }
.gallery-space.phone .canvas-stage { padding: 12px; }
.gallery-space.phone .frame-4x3 { width: 100%; }
.gallery-space.phone .filmstrip { padding: 8px 12px 10px; }
.gallery-space.phone .film-card { width: 84px; }
</style>
