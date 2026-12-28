<template>
  <div class="renders-page">
    <header class="renders-header">
      <div class="header-left">
        <h1>我的效果图</h1>
        <select
          v-if="planGroups.length"
          v-model="planFilter"
          class="plan-select"
          aria-label="按户型筛选"
        >
          <option value="all">全部户型 ({{ succeededJobs.length }})</option>
          <option v-for="group in planGroups" :key="group.key" :value="group.key">
            {{ group.name }} ({{ group.jobs.length }})
          </option>
        </select>
        <span v-if="!loading && succeededJobs.length" class="total-hint">
          当前显示 {{ totalVisibleCount }} 张
        </span>
      </div>
    </header>

    <div class="renders-body">
      <div v-if="loading" class="state-box">正在加载效果图…</div>
      <div v-else-if="loadError" class="state-box">
        <p>{{ loadError }}</p>
        <button type="button" class="btn primary sm" @click="load">重试</button>
      </div>
      <div v-else-if="!succeededJobs.length" class="state-box">
        <p>还没有生成过效果图，打开任意户型方案即可开始 AI 出图。</p>
        <RouterLink to="/plans" class="btn primary sm link-cta">前往我的方案</RouterLink>
      </div>

      <div v-else class="groups-container">
        <section v-for="group in visibleGroups" :key="group.key" class="plan-section">
          <div class="section-head">
            <div class="section-title-wrap">
              <h2>{{ group.name }}</h2>
              <span class="section-meta">{{ group.jobs.length }} 张</span>
            </div>
            <div class="section-actions">
              <button
                v-if="shouldShowCollapseToggle(group)"
                type="button"
                class="btn sm subtle"
                @click="toggleExpand(group.key)"
              >
                {{ isGroupExpanded(group) ? "收起" : `展开全部 (${getGroupJobs(group).length})` }}
              </button>
              <button
                v-if="group.planExists && group.planId"
                type="button"
                class="btn sm"
                @click="router.push({ path: `/plans/${group.planId}`, query: { studio: '1' } })"
              >
                去该户型出图
              </button>
            </div>
          </div>

          <!-- 该户型独立的空间筛选胶囊 -->
          <div class="room-pills">
            <button
              type="button"
              class="pill"
              :class="{ active: getRoomFilter(group.key) === 'all' }"
              @click="setRoomFilter(group.key, 'all')"
            >
              全部空间 ({{ group.jobs.length }})
            </button>
            <button
              v-for="room in group.rooms"
              :key="room.name"
              type="button"
              class="pill"
              :class="{ active: getRoomFilter(group.key) === room.name }"
              @click="setRoomFilter(group.key, room.name)"
            >
              {{ room.name }} ({{ room.count }})
            </button>
          </div>

          <div class="cards-grid">
            <article
              v-for="job in getShownJobs(group)"
              :key="job.id"
              class="render-card"
              @click="openLightbox(job, group.key)"
            >
              <div class="card-thumb">
                <img
                  v-if="job.result_image_url"
                  :src="job.result_image_url"
                  :alt="`${job.room_label || '空间'}效果图`"
                  loading="lazy"
                />
                <span class="room-tag">{{ job.room_label || "空间" }} · v{{ job.version ?? 1 }}</span>
              </div>
              <div class="card-meta">
                <span class="style-name">{{ job.style_template?.name || "AI 效果图" }}</span>
                <span class="time-text">{{ formatTime(job.created_at) }}</span>
              </div>
            </article>
          </div>

          <div v-if="getHiddenCount(group) > 0" class="expand-row">
            <button type="button" class="expand-btn" @click="toggleExpand(group.key)">
              还有 {{ getHiddenCount(group) }} 张效果图 · 展开查看
            </button>
          </div>
        </section>
      </div>
    </div>

    <!-- 大图预览弹窗 -->
    <div v-if="lightboxJob" class="lightbox-mask" @click.self="closeLightbox">
      <div class="lightbox-dialog" role="dialog" aria-modal="true" :aria-label="lightboxTitle">
        <div class="lightbox-head">
          <div class="lightbox-title-wrap">
            <strong>{{ lightboxTitle }}</strong>
            <span>{{ lightboxJob.style_template?.name || "AI 效果图" }} · {{ formatTime(lightboxJob.created_at) }}</span>
          </div>
          <button type="button" class="close-btn" aria-label="关闭" @click="closeLightbox">×</button>
        </div>

        <div class="lightbox-stage">
          <img
            v-if="lightboxJob.result_image_url"
            :src="lightboxJob.result_image_url"
            alt="AI 效果图"
            class="frame-img"
          />
          <div
            v-if="lbCompare && lightboxCompareUrl"
            class="frame-before"
            :style="{ clipPath: `inset(0 ${100 - lbSlider}% 0 0)` }"
          >
            <img :src="lightboxCompareUrl" alt="3D 原视角" class="frame-img" />
          </div>

          <button
            v-if="!lbCompare && lightboxList.length > 1"
            type="button"
            class="nav-arrow nav-prev"
            aria-label="上一张"
            @click="stepLightbox(-1)"
          >
            ‹
          </button>
          <button
            v-if="!lbCompare && lightboxList.length > 1"
            type="button"
            class="nav-arrow nav-next"
            aria-label="下一张"
            @click="stepLightbox(1)"
          >
            ›
          </button>

          <div v-if="lbCompare && lightboxCompareUrl" class="compare-overlay" aria-hidden="true">
            <span class="compare-tag tag-left">3D 原视角</span>
            <span class="compare-tag tag-right">AI 效果图</span>
            <div class="compare-divider" :style="{ left: `${lbSlider}%` }">
              <div class="compare-handle">⇆</div>
            </div>
          </div>

          <input
            v-if="lbCompare && lightboxCompareUrl"
            v-model.number="lbSlider"
            type="range"
            min="0"
            max="100"
            class="compare-slider"
            aria-label="原视角与效果图对比"
          />
        </div>

        <div class="lightbox-foot">
          <div class="foot-left">
            <span v-if="lightboxList.length > 1" class="counter-badge">
              {{ lightboxIndex + 1 }} / {{ lightboxList.length }}
            </span>
            <span class="aigc-note">AI 生成效果图，仅供参考</span>
          </div>
          <div class="foot-actions">
            <button
              v-if="lightboxCompareUrl"
              type="button"
              class="btn sm toggle-btn"
              :class="{ active: lbCompare }"
              @click="lbCompare = !lbCompare"
            >
              <span>◧</span>
              <span>对比 3D</span>
            </button>
            <button
              v-if="lightboxJob.user_plan_id && planNameMap[lightboxJob.user_plan_id]"
              type="button"
              class="btn sm"
              @click="goToPlan(lightboxJob.user_plan_id)"
            >
              去该户型编辑
            </button>
            <a
              v-if="lightboxJob.result_image_url"
              :href="lightboxJob.result_image_url"
              :download="downloadName"
              target="_blank"
              rel="noopener"
              class="btn sm link-cta"
            >
              下载
            </a>
            <button
              type="button"
              class="btn primary sm"
              @click="openConsult(lightboxJob)"
            >
              预约设计师
            </button>
          </div>
        </div>
      </div>
    </div>

    <ConsultModal
      v-if="consultJob"
      :user-plan-id="consultJob.user_plan_id"
      :render-job-id="consultJob.id"
      :style-template-id="consultJob.style_template?.id"
      :render-image-url="consultJob.result_image_url"
      :room-label="consultJob.room_label"
      :style-name="consultJob.style_template?.name"
      @close="consultJob = null"
      @submitted="showToast('预约已收到，设计师将尽快联系您')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import { api, type RenderJobListItem } from "../api/client";
import ConsultModal from "../editor/ConsultModal.vue";
import { showToast } from "../feedback";
import { errorText, withSession } from "../session";

const GROUP_COLLAPSE_LIMIT = 4;
const UNGROUPED_KEY = "__ungrouped__";

interface PlanGroup {
  key: string;
  planId: string | null;
  planExists: boolean;
  name: string;
  jobs: RenderJobListItem[];
  rooms: { name: string; count: number }[];
}

const route = useRoute();
const router = useRouter();
const loading = ref(true);
const loadError = ref("");
const jobs = ref<RenderJobListItem[]>([]);
const planNameMap = ref<Record<string, string>>({});

const planFilter = ref("all");
const roomFiltersByPlan = reactive<Record<string, string>>({});
const expandedPlans = reactive<Record<string, boolean>>({});

const lightboxJobId = ref<string | null>(null);
const lightboxGroupKey = ref<string | null>(null);
const lbCompare = ref(false);
const lbSlider = ref(50);
const consultJob = ref<RenderJobListItem | null>(null);

const succeededJobs = computed(() =>
  jobs.value.filter((j) => j.status === "SUCCEEDED" && j.result_image_url),
);

const planGroups = computed<PlanGroup[]>(() => {
  const map = new Map<
    string,
    { planId: string | null; planExists: boolean; name: string; jobs: RenderJobListItem[] }
  >();
  for (const job of succeededJobs.value) {
    const pid = job.user_plan_id || null;
    const key = pid ?? UNGROUPED_KEY;
    if (!map.has(key)) {
      const planExists = Boolean(pid && planNameMap.value[pid]);
      const name =
        (pid && planNameMap.value[pid]) ||
        job.floor_plan_snapshot?.name ||
        (pid ? "未保存方案" : "其他效果图");
      map.set(key, { planId: pid, planExists, name, jobs: [] });
    }
    map.get(key)!.jobs.push(job);
  }
  return [...map.entries()].map(([key, g]) => {
    const roomCount = new Map<string, number>();
    for (const j of g.jobs) {
      const r = j.room_label || "空间";
      roomCount.set(r, (roomCount.get(r) ?? 0) + 1);
    }
    return {
      key,
      planId: g.planId,
      planExists: g.planExists,
      name: g.name,
      jobs: g.jobs,
      rooms: [...roomCount.entries()].map(([name, count]) => ({ name, count })),
    };
  });
});

const visibleGroups = computed(() =>
  planFilter.value === "all"
    ? planGroups.value
    : planGroups.value.filter((g) => g.key === planFilter.value),
);

const totalVisibleCount = computed(() =>
  visibleGroups.value.reduce((sum, g) => sum + getGroupJobs(g).length, 0),
);

function getRoomFilter(groupKey: string): string {
  return roomFiltersByPlan[groupKey] || "all";
}

function setRoomFilter(groupKey: string, room: string) {
  roomFiltersByPlan[groupKey] = room;
}

function getGroupJobs(group: PlanGroup): RenderJobListItem[] {
  const rf = getRoomFilter(group.key);
  return rf === "all"
    ? group.jobs
    : group.jobs.filter((j) => (j.room_label || "空间") === rf);
}

function isGroupExpanded(group: PlanGroup): boolean {
  return (
    planFilter.value !== "all" ||
    getRoomFilter(group.key) !== "all" ||
    Boolean(expandedPlans[group.key])
  );
}

function shouldShowCollapseToggle(group: PlanGroup): boolean {
  return (
    planFilter.value === "all" &&
    getRoomFilter(group.key) === "all" &&
    getGroupJobs(group).length > GROUP_COLLAPSE_LIMIT
  );
}

function getShownJobs(group: PlanGroup): RenderJobListItem[] {
  const all = getGroupJobs(group);
  return isGroupExpanded(group) ? all : all.slice(0, GROUP_COLLAPSE_LIMIT);
}

function getHiddenCount(group: PlanGroup): number {
  return Math.max(0, getGroupJobs(group).length - getShownJobs(group).length);
}

function toggleExpand(groupKey: string) {
  expandedPlans[groupKey] = !expandedPlans[groupKey];
}

const lightboxList = computed<RenderJobListItem[]>(() => {
  if (!lightboxGroupKey.value) return [];
  const group = planGroups.value.find((g) => g.key === lightboxGroupKey.value);
  return group ? getGroupJobs(group) : [];
});

const lightboxIndex = computed(() => {
  if (!lightboxJobId.value) return 0;
  const idx = lightboxList.value.findIndex((j) => j.id === lightboxJobId.value);
  return idx >= 0 ? idx : 0;
});

const lightboxJob = computed<RenderJobListItem | null>(
  () => lightboxList.value[lightboxIndex.value] ?? null,
);

const lightboxCompareUrl = computed(
  () => lightboxJob.value?.preview_image_url || lightboxJob.value?.base_image_url || null,
);

const lightboxTitle = computed(() => {
  const job = lightboxJob.value;
  if (!job) return "";
  const group = planGroups.value.find((g) => g.key === lightboxGroupKey.value);
  return `${group?.name || ""} · ${job.room_label || "空间"} v${job.version ?? 1}`;
});

const downloadName = computed(() => {
  const job = lightboxJob.value;
  if (!job) return "render.jpg";
  const room = (job.room_label || "空间").replace(/[^\w\u4e00-\u9fa5-]+/g, "_");
  return `${room}-v${job.version ?? 1}.jpg`;
});

function openLightbox(job: RenderJobListItem, groupKey: string) {
  lightboxGroupKey.value = groupKey;
  lightboxJobId.value = job.id;
  lbCompare.value = false;
  lbSlider.value = 50;
}

function closeLightbox() {
  lightboxJobId.value = null;
  lightboxGroupKey.value = null;
}

function stepLightbox(delta: number) {
  const list = lightboxList.value;
  if (list.length < 2) return;
  const next = list[(lightboxIndex.value + delta + list.length) % list.length];
  lightboxJobId.value = next.id;
}

function goToPlan(planId: string) {
  closeLightbox();
  void router.push(`/plans/${planId}`);
}

function openConsult(job: RenderJobListItem) {
  consultJob.value = job;
}

function formatTime(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  return `${m}-${d} ${hh}:${mm}`;
}

async function loadAllPlanNames(): Promise<Record<string, string>> {
  const names: Record<string, string> = {};
  let page = 1;
  while (page <= 10) {
    const res = await withSession(() => api.listPlans(page)).catch(() => null);
    if (!res) break;
    for (const p of res.items) {
      names[p.id] = p.document.name || p.floor_plan.name;
    }
    if (res.items.length === 0 || Object.keys(names).length >= res.total) break;
    page += 1;
  }
  return names;
}

function applyPlanQuery() {
  const q = typeof route.query.plan === "string" ? route.query.plan : "";
  if (q && planGroups.value.some((g) => g.key === q)) {
    planFilter.value = q;
  } else if (!q) {
    planFilter.value = "all";
  }
}

watch(
  () => route.query.plan,
  () => {
    applyPlanQuery();
  },
);

async function load() {
  loading.value = true;
  loadError.value = "";
  try {
    const [jobList, names] = await Promise.all([
      withSession(() => api.listRenderJobs()),
      loadAllPlanNames(),
    ]);
    if (!jobList) return;
    jobs.value = jobList;
    planNameMap.value = names;
    applyPlanQuery();
  } catch (error) {
    loadError.value = errorText(error);
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  void load();
});
</script>

<style scoped>
.renders-page {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  background: var(--paper, #faf7f2);
}

.renders-header {
  flex: none;
  padding: 14px 28px;
  border-bottom: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.header-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}

.header-left h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--ink, #2c2620);
}

.plan-select {
  height: 32px;
  padding: 0 28px 0 12px;
  border: 1px solid var(--line, #e4ddd2);
  border-radius: 8px;
  background: var(--paper, #faf7f2);
  color: var(--ink, #2c2620);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}

.total-hint {
  font-size: 12px;
  color: var(--muted, #8a8177);
}

.renders-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 28px 32px;
}

.state-box {
  display: grid;
  place-items: center;
  align-content: center;
  gap: 12px;
  min-height: 280px;
  color: var(--ink-3, #6f675d);
  text-align: center;
}

.groups-container {
  max-width: 1200px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 24px;
}

.plan-section {
  padding: 18px 20px;
  border-radius: 16px;
  border: 1px solid #ece5da;
  background: rgba(255, 255, 255, 0.72);
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
}

.section-title-wrap {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}

.section-title-wrap h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--ink, #2c2620);
}

.section-meta {
  font-size: 12px;
  color: var(--muted, #8a8177);
}

.section-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.room-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  margin-bottom: 14px;
  scrollbar-width: none;
}

.room-pills::-webkit-scrollbar {
  display: none;
}

.pill {
  flex: none;
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  color: var(--ink-2, #4d463e);
  font-size: 12px;
  cursor: pointer;
  transition: background-color 0.15s, border-color 0.15s, color 0.15s;
}

.pill:hover {
  background: var(--paper-2, #f5f1ea);
}

.pill.active {
  border-color: var(--accent, #b5542c);
  background: var(--accent, #b5542c);
  color: #fff;
  font-weight: 500;
}

.cards-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.render-card {
  display: flex;
  flex-direction: column;
  border-radius: 12px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  overflow: hidden;
  cursor: pointer;
  transition: box-shadow 0.15s, border-color 0.15s;
}

.render-card:hover {
  border-color: #d5c9b8;
  box-shadow: 0 6px 20px rgba(44, 38, 32, 0.08);
}

.card-thumb {
  position: relative;
  width: 100%;
  aspect-ratio: 4 / 3;
  background: #1f1b18;
  overflow: hidden;
}

.card-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.room-tag {
  position: absolute;
  left: 8px;
  top: 8px;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(20, 18, 16, 0.52);
  color: #fff;
  font-size: 11px;
}

.card-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 11px;
}

.style-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--ink, #2c2620);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.time-text {
  flex: none;
  font-size: 11px;
  color: var(--muted, #8a8177);
  font-variant-numeric: tabular-nums;
}

.expand-row {
  display: flex;
  justify-content: center;
  margin-top: 14px;
}

.expand-btn {
  height: 32px;
  padding: 0 16px;
  border-radius: 999px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  color: var(--ink-2, #4d463e);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.expand-btn:hover {
  background: var(--paper-2, #f5f1ea);
}

.btn.sm {
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  font-size: 13px;
}

.btn.subtle {
  border-color: transparent;
  background: var(--paper-2, #f5f1ea);
}

.link-cta {
  text-decoration: none;
}

/* 大图预览弹窗 */
.lightbox-mask {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  background: rgba(20, 18, 16, 0.62);
  backdrop-filter: blur(2px);
}

.lightbox-dialog {
  width: min(880px, 100%);
  max-height: 92vh;
  display: flex;
  flex-direction: column;
  border-radius: 16px;
  background: #fff;
  overflow: hidden;
  box-shadow: 0 24px 64px rgba(0, 0, 0, 0.32);
}

.lightbox-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: 48px;
  padding: 0 16px;
  border-bottom: 1px solid #efe9df;
  flex: none;
}

.lightbox-title-wrap {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}

.lightbox-title-wrap strong {
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lightbox-title-wrap span {
  font-size: 12px;
  color: var(--muted, #8a8177);
  white-space: nowrap;
}

.close-btn {
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--ink-3, #6f675d);
  font-size: 20px;
  cursor: pointer;
}

.close-btn:hover {
  background: var(--paper-2, #f5f1ea);
}

.lightbox-stage {
  position: relative;
  width: 100%;
  aspect-ratio: 4 / 3;
  background: #1f1b18;
  user-select: none;
  overflow: hidden;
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
  background: rgba(20, 18, 16, 0.42);
  color: #fff;
  font-size: 20px;
  display: grid;
  place-items: center;
  cursor: pointer;
}

.nav-arrow:hover {
  background: rgba(20, 18, 16, 0.68);
}

.nav-prev { left: 12px; }
.nav-next { right: 12px; }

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

.tag-left { left: 12px; }
.tag-right { right: 12px; }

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

.lightbox-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  min-height: 54px;
  padding: 8px 16px;
  border-top: 1px solid #efe9df;
  background: #fff;
  flex: none;
}

.foot-left,
.foot-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.counter-badge {
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid var(--line, #e4ddd2);
  background: var(--paper-2, #f5f1ea);
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.aigc-note {
  font-size: 12px;
  color: var(--muted, #8a8177);
}

.toggle-btn.active {
  border-color: var(--accent, #b5542c);
  background: #fdf3ec;
  color: var(--accent, #b5542c);
}

@media (max-width: 1024px) {
  .cards-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .renders-header,
  .renders-body {
    padding-left: 14px;
    padding-right: 14px;
  }

  .cards-grid {
    grid-template-columns: 1fr;
  }
}
</style>
