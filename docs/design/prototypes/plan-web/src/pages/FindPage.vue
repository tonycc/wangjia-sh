<template>
  <div class="find" :class="{ searched: community }">
    <div class="ask">
      <h1 v-if="!community">你家在哪个小区？</h1>
      <div class="bar">
        <div class="city">
          <button :aria-expanded="cityOpen" @click.stop="cityOpen = !cityOpen"><Icon name="pin" :size="18" />{{ city }}<Icon name="down" :size="16" /></button>
          <div v-if="cityOpen" class="pop cities" @click.stop>
            <section v-for="province in PROVINCES" :key="province.name">
              <h3>{{ province.name }}</h3>
              <button v-for="name in province.cities" :key="name" class="chip" :class="{ on: name === city }" @click="pickCity(name)">{{ name }}</button>
            </section>
          </div>
        </div>
        <div class="word">
          <Icon name="search" />
          <input id="community" v-model="keyword" placeholder="小区名称" autocomplete="off" aria-label="小区名称" @input="onInput" @focus="listOpen = true" @click.stop @keydown.enter="!$event.isComposing && results[0] && pick(results[0])" @keydown.esc="listOpen = false" />
          <div v-if="listOpen && (suggested.length || keyword.trim())" class="pop list">
            <p v-if="error">{{ error }}</p>
            <p v-else-if="searching && !results.length">正在搜索…</p>
            <p v-else-if="!suggested.length">{{ city }}没有找到「{{ keyword.trim() }}」</p>
            <button v-for="item in suggested" :key="item.id" @click="pick(item)">
              <strong>{{ item.name }}</strong><span>{{ item.city }} {{ item.region }}</span>
            </button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="!community" class="shelf">
      <button
        v-for="id in ['sz-sunshine-5', 'sz-sunshine-0', 'sz-starlight-8', 'sz-sunshine-2']"
        :key="id"
        class="shelf-card"
        @click="open = floorPlan(id) ?? null"
      >
        <PlanFigure :document="shellOf(id)" />
      </button>
    </div>

    <div v-else class="result">
      <div class="top">
        <h1>{{ community.name }}</h1>
        <div v-if="plans?.length" class="filters">
          <button v-for="count in roomCounts" :key="count" class="chip" :class="{ on: rooms === count }" @click="rooms = count">{{ count ? `${count}室` : "全部" }}</button>
        </div>
      </div>
      <p v-if="planError" class="failed">{{ planError }} <button class="link" @click="pick(community)">重试</button></p>
      <div v-else-if="!plans" class="grid"><div v-for="n in 6" :key="n" class="ghost" /></div>
      <div v-else class="grid">
        <button v-for="plan in shown" :key="plan.id" class="card" @click="open = plan">
          <PlanFigure :document="shellOf(plan.id)" :label="plan.name" />
          <strong>{{ plan.name }}</strong>
          <span>{{ plan.layout }} · {{ plan.area }}㎡</span>
        </button>
      </div>
    </div>

    <Modal v-if="open" :title="`${open.community} ${open.name}`" :width="640" @close="open = null">
      <div class="preview"><PlanFigure :document="shellOf(open.id)" /></div>
      <p class="spec">{{ open.layout }} · {{ open.area }}㎡</p>
      <div class="actions">
        <button v-if="mine.length" class="btn" @click="go(`/edit/${mine[0].id}`)">继续编辑「{{ mine[0].name }}」</button>
        <button class="btn primary" @click="go(`/new/${open.id}`)">开始布置</button>
      </div>
    </Modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from "vue";
import { errorText, go, signedIn, withSession } from "../app";
import { PROVINCES, floorPlan, plansOf, recentCommunities, searchCommunities, searchPlans, shellOf, type Community, type FloorPlan } from "../server";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";
import PlanFigure from "../ui/PlanFigure.vue";

const city = ref("深圳");
const cityOpen = ref(false);
const keyword = ref("");
const listOpen = ref(false);
const searching = ref(false);
const results = shallowRef<Community[]>([]);
const error = ref("");
const community = shallowRef<Community | null>(null);
const plans = shallowRef<FloorPlan[] | null>(null);
const planError = ref("");
const rooms = ref(0);
const open = shallowRef<FloorPlan | null>(null);

const suggested = computed(() => (keyword.value.trim() ? results.value : recentCommunities()));
const roomCount = (plan: FloorPlan) => Number(plan.layout[0]);
const roomCounts = computed(() => [0, ...[...new Set((plans.value ?? []).map(roomCount))].sort()]);
const shown = computed(() => (plans.value ?? []).filter((plan) => !rooms.value || roomCount(plan) === rooms.value));
const mine = computed(() => (open.value ? plansOf(open.value.id) : []));

let timer = 0;
let request = 0;
function onInput() {
  listOpen.value = true;
  error.value = "";
  clearTimeout(timer);
  timer = window.setTimeout(search, 250);
}
async function search() {
  const current = ++request;
  if (!keyword.value.trim()) {
    results.value = [];
    return;
  }
  searching.value = true;
  try {
    const found = await withSession(() => searchCommunities(city.value, keyword.value));
    if (!found) signedIn.value = false;
    else if (current === request) results.value = found;
  } catch (reason) {
    if (current === request) {
      results.value = [];
      error.value = errorText(reason);
    }
  } finally {
    if (current === request) searching.value = false;
  }
}
function pickCity(name: string) {
  city.value = name;
  cityOpen.value = false;
  community.value = null;
  keyword.value = "";
  results.value = [];
}
async function pick(item: Community) {
  city.value = item.city;
  keyword.value = item.name;
  listOpen.value = false;
  community.value = item;
  plans.value = null;
  planError.value = "";
  rooms.value = 0;
  try {
    const found = await withSession(() => searchPlans(item));
    if (found) plans.value = found;
    else signedIn.value = false;
  } catch (reason) {
    planError.value = errorText(reason);
  }
}
const hide = () => {
  cityOpen.value = false;
  listOpen.value = false;
};
onMounted(() => document.addEventListener("click", hide));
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
.cities { display: grid; gap: 14px; width: min(420px, calc(100vw - 32px)); padding: 18px; }
.cities section { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.cities h3 { flex: none; width: 52px; font-size: 14px; }
.list { right: 0; overflow: hidden; padding: 6px; }
.list p { padding: 12px 14px; color: var(--muted); }
.list button { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; width: 100%; padding: 12px 14px; border-radius: 9px; text-align: left; }
.list button:hover, .list button:first-of-type:not(:hover) { background: var(--paper); }
.list strong { color: var(--ink); font-weight: 550; }
.list span { flex: none; color: var(--muted); font-size: 14px; }
.shelf { display: flex; flex: 1; align-items: flex-end; justify-content: center; gap: clamp(20px, 4vw, 64px); min-height: 260px; margin-top: 40px; }
.shelf-card { flex: none; padding: 0; border: 0; background: none; cursor: pointer; transition: transform 0.2s; }
.shelf-card:hover { transform: translateY(-10px); }
.shelf svg { flex: none; width: 330px; height: 380px; margin-bottom: -90px; filter: drop-shadow(0 18px 22px rgba(96, 62, 34, 0.2)); }
.shelf-card:nth-child(even) svg { margin-bottom: -30px; }
.result { width: 100%; max-width: 1240px; margin: 0 auto; padding: 30px clamp(16px, 4vw, 40px) 60px; }
.top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; min-height: 40px; margin-bottom: 20px; }
.top h1 { font-size: 25px; }
.filters { display: flex; gap: 8px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 28px 22px; }
.card { display: block; text-align: left; }
.card svg { width: 100%; height: 230px; margin-bottom: 10px; padding: 18px; border-radius: 14px; background: var(--paper); transition: background-color 0.15s; }
.card:hover svg { background: #f3e7d8; }
.card strong { display: block; color: var(--ink); font-size: 16px; font-weight: 650; }
.card span { color: var(--muted); font-size: 14px; }
.ghost { height: 230px; border-radius: 14px; background: var(--paper); animation: pulse 1.2s ease-in-out infinite alternate; }
.preview { padding: 18px; border-radius: 12px; background: var(--paper); }
.preview svg { width: 100%; height: min(46vh, 400px); }
.spec { margin: 14px 0 18px; }
.actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; }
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
  .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px 12px; }
  .card svg { height: 150px; padding: 10px; }
  .actions .btn { flex: 1 1 100%; }
  .actions .btn:last-child { order: -1; }
}
</style>
