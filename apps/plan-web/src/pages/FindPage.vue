<template>
  <div class="find" :class="{ searched: community }">
    <div class="ask">
      <h1 v-if="!community">你家在哪个小区？</h1>
      <div class="bar">
        <div class="city">
          <button :aria-expanded="cityOpen" @click.stop="toggleCities"><Icon name="pin" :size="18" />{{ city?.name ?? "选择城市" }}<Icon name="down" :size="16" /></button>
          <div v-if="cityOpen" class="pop cities" @click.stop>
            <CityPicker v-if="areas" :areas="areas" :current="city" @pick="pickCity" />
            <p v-else class="tip">{{ areaError || "正在加载城市…" }} <button v-if="areaError" class="link" @click="loadAreas">重试</button></p>
          </div>
        </div>
        <div class="word">
          <Icon name="search" />
          <input id="community" v-model="keyword" maxlength="64" placeholder="小区名称" autocomplete="off" aria-label="小区名称" @input="onInput" @focus="listOpen = true" @click.stop @keydown.enter="!$event.isComposing && results[0] && pick(results[0])" @keydown.esc="listOpen = false" />
          <div v-if="listOpen && (suggested.length || typed)" class="pop list" @click.stop>
            <p v-if="error">{{ error }} <button class="link" @click="search">重试</button></p>
            <p v-else-if="searching && !results.length">正在搜索…</p>
            <p v-else-if="typed && typed.length < 2">再输入一个字</p>
            <p v-else-if="!suggested.length">{{ city?.name }}没有找到「{{ typed }}」</p>
            <button v-for="item in error ? [] : suggested" :key="item.community_id" class="option" @click="pick(item)">
              <strong>{{ item.name }}</strong><span>{{ item.city_name }} {{ item.region_name }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="!community" class="shelf" aria-hidden="true">
      <PlanFigure v-for="key in SHELF" :key="key" :document="sampleShell(key)" />
    </div>

    <div v-else class="result">
      <div class="top">
        <h1>{{ community.name }}</h1>
        <div class="filter-panel">
          <div class="filter-line">
            <span class="filter-label">房型</span>
            <div class="filters">
              <button v-for="option in ROOM_FILTERS" :key="option.label" class="chip" :class="{ on: rooms === option.value }" @click="filterRooms(option.value)">{{ option.label }}</button>
            </div>
          </div>
          <div class="filter-line">
            <span class="filter-label">面积</span>
            <div class="filters">
              <button v-for="option in AREA_FILTERS" :key="option.label" class="chip" :class="{ on: area === option.value }" @click="filterArea(option.value)">{{ option.label }}</button>
            </div>
          </div>
        </div>
      </div>
      <div v-if="plans" class="grid">
        <button v-for="plan in plans" :key="plan.plan_id" class="card" @click="openPlan(plan)">
          <PlanThumb class="figure" :src="plan.thumbnail_url" :alt="plan.name" />
          <strong>{{ plan.name }}</strong>
          <span>{{ specOf(plan) }}</span>
        </button>
        <template v-if="loadingPlans"><div v-for="n in 6" :key="n" class="ghost" /></template>
      </div>
      <p v-if="planError" class="failed">{{ planError }} <button class="link" @click="loadPlans">重试</button></p>
      <p v-else-if="!loadingPlans && !plans.length" class="none">没有找到符合条件的户型</p>
      <div v-else-if="!loadingPlans && plans.length < total" class="more"><button class="btn" @click="loadPlans">更多户型</button></div>
    </div>

    <Modal v-if="opened" :title="planName(opened)" :width="640" @close="opened = null">
      <div class="preview"><PlanThumb class="figure" :src="opened.thumbnail_url" :alt="opened.name" /></div>
      <p class="spec">{{ specOf(opened) }}</p>
      <div class="actions">
        <button v-if="mine" class="btn" :disabled="opening" @click="router.push(`/plans/${mine.id}`)">继续编辑「{{ mine.document.name }}」</button>
        <button class="btn primary" :disabled="opening" @click="startArrange(opened)">{{ opening ? "正在进入…" : "开始布置" }}</button>
      </div>
    </Modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from "vue";
import { useRouter } from "vue-router";
import { AREA_FILTERS, ROOM_FILTERS, type AreaFilterValue, type RoomFilterValue } from "@tonycc/plan-editor-vue";
import { api, type Areas, type Community, type FloorPlan, type UserPlan } from "../api/client";
import { prefetchCatalog, preloadEditor, setOpeningPreview } from "../editor/preload";
import { sampleShell } from "../home/sampleHome";
import { planName } from "../planName";
import { lastCity, recentCommunities, rememberCity, rememberCommunity, type City } from "../recent";
import { errorText, signedOut, withSession } from "../session";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";
import PlanFigure from "../ui/PlanFigure.vue";
import PlanThumb from "../ui/PlanThumb.vue";
import CityPicker from "./CityPicker.vue";

const SHELF = ["four", "three", "one", "threePlus"] as const;
const PAGE_SIZE = 24;
const router = useRouter();

/** 会话过期且用户没有重新登录时回到首页。 */
async function call<T>(run: () => Promise<T>): Promise<T | null> {
  const result = await withSession(run);
  if (result === null) signedOut();
  return result;
}

/* ---------- 城市 ---------- */
const areas = shallowRef<Areas | null>(null);
const areaError = ref("");
const city = shallowRef<City | null>(lastCity());
const cityOpen = ref(false);

async function loadAreas() {
  areaError.value = "";
  try {
    areas.value = await call(api.areas);
  } catch (reason) {
    areaError.value = errorText(reason);
  }
}
function toggleCities() {
  cityOpen.value = !cityOpen.value;
  if (cityOpen.value && !areas.value) void loadAreas();
}
function pickCity(next: City) {
  city.value = { id: next.id, name: next.name };
  rememberCity(city.value);
  cityOpen.value = false;
  results.value = [];
  // 换城市时清掉原小区；先输入小区再选城市的，接着搜。
  if (community.value) keyword.value = "";
  community.value = null;
  if (typed.value.length >= 2) {
    listOpen.value = true;
    void search();
  }
  document.getElementById("community")?.focus();
}

/* ---------- 小区 ---------- */
const keyword = ref("");
const typed = computed(() => keyword.value.trim());
const listOpen = ref(false);
const searching = ref(false);
const results = shallowRef<Community[]>([]);
const error = ref("");
const suggested = computed(() => (typed.value ? results.value : recentCommunities()));

let timer = 0;
let request = 0;
function onInput() {
  listOpen.value = true;
  error.value = "";
  request += 1;
  clearTimeout(timer);
  // 旧结果不能留着，否则马上按回车会进入上一个小区。
  results.value = [];
  searching.value = typed.value.length >= 2;
  if (searching.value) timer = window.setTimeout(search, 350);
}
async function search() {
  const current = ++request;
  const area = city.value;
  if (!area) {
    // 先选城市，选好后接着搜已输入的小区。
    searching.value = false;
    listOpen.value = false;
    cityOpen.value = true;
    if (!areas.value) void loadAreas();
    return;
  }
  error.value = "";
  searching.value = true;
  try {
    const found = await call(() => api.searchCommunities(area.id, typed.value));
    if (found && current === request) results.value = found;
  } catch (reason) {
    if (current === request) {
      results.value = [];
      error.value = errorText(reason);
    }
  } finally {
    if (current === request) searching.value = false;
  }
}

/* ---------- 户型 ---------- */
const community = shallowRef<Community | null>(null);
const rooms = ref<RoomFilterValue>(null);
const area = ref<AreaFilterValue>(null);
const plans = shallowRef<FloorPlan[]>([]);
const total = ref(0);
const loadingPlans = ref(false);
const planError = ref("");
let planRequest = 0;

const specOf = (plan: FloorPlan) => [plan.room_summary, `${Math.round(plan.area_square_meters)}㎡`].filter(Boolean).join(" · ");

function resetPlans() {
  plans.value = [];
  total.value = 0;
  void loadPlans();
}
function pick(item: Community) {
  city.value = { id: item.city_id, name: item.city_name };
  rememberCity(city.value);
  rememberCommunity(item);
  keyword.value = item.name;
  listOpen.value = false;
  community.value = item;
  rooms.value = null;
  area.value = null;
  resetPlans();
}
function filterRooms(value: RoomFilterValue) {
  if (rooms.value === value && !planError.value) return;
  rooms.value = value;
  resetPlans();
}
function filterArea(value: AreaFilterValue) {
  if (area.value === value && !planError.value) return;
  area.value = value;
  resetPlans();
}
async function loadPlans() {
  const target = community.value;
  if (!target) return;
  const current = ++planRequest;
  planError.value = "";
  loadingPlans.value = true;
  try {
    const page = await call(() => api.searchFloorPlans({
      area_id: target.city_id,
      keyword: target.name,
      community_id: target.community_id,
      spec_type: rooms.value,
      area_type: area.value,
      start: plans.value.length,
      num: PAGE_SIZE,
    }));
    if (!page || current !== planRequest) return;
    const known = new Set(plans.value.map(({ plan_id: id }) => id));
    const fresh = (page.items ?? []).filter(({ plan_id: id }) => !known.has(id));
    plans.value = [...plans.value, ...fresh];
    // 上游给出的总数可能偏大，取不到新户型时不再提供「更多」。
    total.value = fresh.length ? page.total : plans.value.length;
  } catch (reason) {
    if (current === planRequest) planError.value = errorText(reason);
  } finally {
    if (current === planRequest) loadingPlans.value = false;
  }
}

const opened = shallowRef<FloorPlan | null>(null);
const opening = ref(false);
/** 最近保存过的同户型方案。 */
const mine = shallowRef<UserPlan | null>(null);
async function openPlan(plan: FloorPlan) {
  opened.value = plan;
  mine.value = null;
  preloadEditor();
  prefetchCatalog();
  const saved = await api.listPlans().catch(() => null);
  if (opened.value === plan) mine.value = saved?.items.find((item) => item.floor_plan.source_plan_id === plan.plan_id) ?? null;
}
async function startArrange(plan: FloorPlan) {
  if (opening.value) return;
  opening.value = true;
  setOpeningPreview({
    floorPlanId: plan.plan_id,
    name: planName(plan),
    spec: specOf(plan),
    thumbnailUrl: plan.thumbnail_url ?? "",
  });
  try {
    await router.push({ path: `/new/${encodeURIComponent(plan.plan_id)}` });
  } finally {
    opening.value = false;
  }
}

const hide = () => {
  cityOpen.value = false;
  listOpen.value = false;
};
onMounted(() => {
  document.addEventListener("click", hide);
  if (!city.value) void loadAreas();
});
onBeforeUnmount(() => {
  document.removeEventListener("click", hide);
  clearTimeout(timer);
});
</script>

<style scoped>
.find { display: flex; flex: 1; flex-direction: column; background: linear-gradient(#fff 0, #fff 44%, var(--paper) 44%); overflow: hidden; }
.find.searched { background: #fff; overflow: visible; }
.ask { position: relative; z-index: 6; display: grid; justify-items: center; gap: 28px; padding: clamp(40px, 9vh, 96px) 16px 0; }
.ask h1 { font-size: clamp(27px, 3.4vw, 42px); }
.searched .ask { padding-top: 24px; }
.bar { display: flex; width: 100%; max-width: 640px; height: 58px; border: 1px solid #d9ccb9; border-radius: 14px; background: #fff; box-shadow: 0 12px 34px rgba(96, 62, 34, 0.12); }
.searched .bar { height: 50px; box-shadow: none; }
.bar:focus-within { border-color: var(--accent); }
.city { position: relative; flex: none; border-right: 1px solid var(--line); }
.city > button { display: flex; align-items: center; gap: 6px; height: 100%; padding: 0 14px 0 18px; font-weight: 550; white-space: nowrap; }
.word { position: relative; display: flex; flex: 1; align-items: center; gap: 10px; padding: 0 16px; }
.word input { flex: 1; width: 100%; height: 100%; border: 0; outline: none; background: none; color: var(--ink); font-size: 17px; }
.pop { position: absolute; top: calc(100% + 10px); left: 0; z-index: 8; border: 1px solid var(--line); border-radius: 14px; background: #fff; box-shadow: 0 20px 44px rgba(44, 38, 32, 0.18); }
.cities { width: min(460px, calc(100vw - 32px)); }
.list { right: 0; overflow: hidden; padding: 6px; }
.list p { padding: 12px 14px; color: var(--muted); }
.tip { padding: 16px; }
.list .option { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; width: 100%; padding: 12px 14px; border-radius: 9px; text-align: left; }
.list .option:hover, .list .option:first-of-type:not(:hover) { background: var(--paper); }
.list strong { color: var(--ink); font-weight: 550; }
.list span { flex: none; color: var(--muted); font-size: 14px; }
.shelf { display: flex; flex: 1; align-items: flex-end; justify-content: center; gap: clamp(20px, 4vw, 64px); min-height: 260px; margin-top: 40px; }
.shelf svg { flex: none; width: 330px; height: 380px; margin-bottom: -90px; filter: drop-shadow(0 18px 22px rgba(96, 62, 34, 0.2)); }
.shelf svg:nth-child(even) { margin-bottom: -30px; }
.result { width: 100%; margin: 0 auto; padding: 30px clamp(16px, 4vw, 56px) 60px; }
.top { display: flex; flex-direction: column; gap: 14px; margin-bottom: 24px; }
.top h1 { font-size: 25px; }
.filter-panel { display: flex; flex-direction: column; gap: 10px; }
.filter-line { display: flex; align-items: flex-start; gap: 12px; }
.filter-label { flex: none; line-height: 32px; color: var(--muted); font-size: 14px; }
.filters { display: flex; flex-wrap: wrap; gap: 8px; flex: 1; min-width: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(max(220px, calc((100% - 5 * 22px) / 6 - 1px)), 1fr)); gap: 28px 22px; }
.card { display: block; text-align: left; }
.card .figure { width: 100%; aspect-ratio: 10 / 9; margin-bottom: 10px; padding: 18px; object-fit: contain; border-radius: 14px; background: var(--paper); transition: background-color 0.15s; }
.card:hover .figure { background: #f3e7d8; }
.card strong { display: block; color: var(--ink); font-size: 16px; font-weight: 650; }
.card span { color: var(--muted); font-size: 14px; }
.ghost { aspect-ratio: 10 / 9; border-radius: 14px; background: var(--paper); animation: pulse 1.2s ease-in-out infinite alternate; }
.preview { padding: 18px; border-radius: 12px; background: var(--paper); }
.preview .figure { width: 100%; height: min(46vh, 400px); object-fit: contain; }
.spec { margin: 14px 0 18px; }
.actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; }
.more { display: grid; justify-items: center; margin-top: 32px; }
.none { padding: 60px 0; color: var(--muted); text-align: center; }
@keyframes pulse { to { opacity: 0.5; } }
@media (max-width: 767px) {
  .ask { gap: 20px; padding-top: 34px; }
  .searched .ask { padding-top: 14px; }
  .bar { height: 52px; }
  .city { position: static; }
  .city > button { padding: 0 8px 0 12px; }
  .word { position: static; padding: 0 12px; }
  .bar { position: relative; }
  .cities { width: 100%; }
  .shelf svg { width: 220px; height: 280px; }
  .filters { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
  .grid { grid-template-columns: repeat(auto-fill, minmax(min(150px, 100%), 1fr)); gap: 20px 12px; }
  .card .figure { padding: 10px; }
  .actions .btn { flex: 1 1 100%; }
  .actions .btn:last-child { order: -1; }
}
</style>
