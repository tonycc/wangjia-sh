<template>
  <div ref="root" class="home" tabindex="-1" :style="{ '--h': `${size.height}px` }">
    <header :class="{ light: LIGHT.includes(chapter) }">
      <button class="mark" aria-label="回到顶部" @click="jump('hero')"><Brand /></button>
      <nav>
        <button v-for="act in CHAPTERS" :key="act.key" :class="{ on: act.key === chapter }" :aria-label="act.title" @click="jump(act.key)">{{ act.char }}</button>
      </nav>
      <button class="go" :class="{ hide: chapter === 'hero' || chapter === 'end' }" @click="login = '/find'">找我家户型</button>
      <button class="enter" @click="login = ''">登录 / 注册</button>
    </header>

    <div class="story">
      <div class="pin" aria-hidden="true"><HomeScene :still="still" @ready="onSceneReady" /></div>

      <section id="act-hero" class="hero on">
        <div class="frame">
          <h1 aria-label="自己家，自己设计">
            <span><Glyph v-for="char in '自己家'" :key="char" :char="char" /></span>
            <span><Glyph v-for="char in '自己设计'" :key="char" :char="char" /></span>
          </h1>
        </div>
        <div class="over">
          <div class="lead">
            <p><span v-for="part in clauses('拆墙、摆家具、换墙面，不会画图也能上手，改完就看到 3D 效果')" :key="part">{{ part }}</span></p>
            <button class="btn primary big" @click="login = '/find'">找我家户型</button>
          </div>
        </div>
      </section>

      <section v-for="act in CHAPTERS.slice(0, 5)" :id="`act-${act.key}`" :key="act.key" :class="[act.key, { on: seen.has(act.key) }]">
        <div class="frame">
          <Glyph class="char" :char="act.char" />
        </div>
        <div class="over">
          <div class="say">
            <h2><span v-for="part in clauses(act.title)" :key="part">{{ part }}</span></h2>
            <button v-if="act.key === 'find'" class="search" aria-label="搜小区" @click="login = '/find'"><Icon name="search" :size="24" /><span>{{ typed }}</span><i /></button>
          </div>
        </div>
      </section>
    </div>

    <section id="act-save" class="save" :class="{ on: seen.has('save') }">
      <div class="note">
        <Glyph class="char" char="存" />
        <h2><span v-for="part in clauses(CHAPTERS[5].title)" :key="part">{{ part }}</span></h2>
      </div>
      <div class="devices" aria-hidden="true">
        <div class="laptop"><img :src="laptop" alt="" /></div>
        <div class="phone"><img :src="phone" alt="" /></div>
      </div>
    </section>

    <section id="act-end" class="end" :class="{ on: seen.has('end') }">
      <div class="tower" aria-hidden="true">
        <img :src="town" alt="" />
        <svg viewBox="0 0 1340 2027" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">
          <g transform="matrix(99.7 0 0 -99.7 101.6 1111)">
            <path v-for="(d, index) in SKETCH" :key="d" :d="d" pathLength="1" :style="{ '--n': index }" />
          </g>
        </svg>
      </div>
      <div class="last">
        <Glyph class="char" char="家" />
        <h2><span v-for="part in clauses('同样的户型，住出自己的样子')" :key="part">{{ part }}</span></h2>
        <button class="btn primary big" @click="login = '/find'">找我家户型</button>
      </div>
      <footer><button @click="doc = 'terms'">用户协议</button><button @click="doc = 'privacy'">隐私政策</button></footer>
    </section>

    <Modal v-if="login !== null" title="登录 / 注册" subtitle="未注册手机号验证后自动创建账号" :width="400" @close="login = null"><LoginForm @done="onDone" /></Modal>
    <LegalModal v-if="doc" :kind="doc" @close="doc = null" />
  </div>
</template>

<script setup lang="ts">
import { defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { wallMaterials } from "@tonycc/plan-editor";
import { buildFurnitureCatalog } from "@tonycc/plan-editor-vue";
import { api, type User } from "../api/client";
import { ACTS, type Beat } from "../home/acts";
import { SKETCH } from "../home/sketch";
import type { Story } from "../home/story";
import { signedIn } from "../session";
import laptop from "../assets/plans.webp";
import phone from "../assets/phone.webp";
import town from "../assets/town.webp";
import Glyph from "../ui/Glyph.vue";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";
import Brand from "./Brand.vue";
import LegalModal, { type LegalKind } from "./LegalModal.vue";
import LoginForm from "./LoginForm.vue";

/** 文字和按钮先显示；three 和样板家随后加载，失败时只是没有房子。 */
const HomeScene = defineAsyncComponent({ loader: () => import("../home/HomeScene.vue"), errorComponent: { render: () => null } });

const CHAPTERS = [
  { key: "find", char: "找", title: "搜小区，找到你家户型图" },
  { key: "place", char: "摆", title: "家具自动摆好，也能随手挪" },
  { key: "wall", char: "拆", title: "拆墙、画墙，格局自己定" },
  { key: "swap", char: "换", title: `${buildFurnitureCatalog([]).length} 款家具、${wallMaterials.length} 种墙面，随便换` },
  { key: "look", char: "看", title: "3D 里转一转，凑近看" },
  { key: "save", char: "存", title: "多存几版，手机电脑接着改" },
];
/** 窄屏上只在逗号后换行。 */
const clauses = (text: string) => text.match(/[^，]+，?/g) ?? [];
const LIGHT = ["look", "end"];
const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const root = ref<HTMLElement | null>(null);
const size = reactive({ width: 1, height: 1 });
const chapter = ref("hero");
const seen = reactive(new Set<string>());
let story: Story | null = null;
function onSceneReady(ready: Story) {
  story = ready;
  story.begin(performance.now() + 200);
}

let sections: { key: string; top: number; height: number }[] = [];
const scroller = () => root.value!.parentElement!;
async function measure() {
  if (!root.value) return;
  size.width = scroller().clientWidth;
  size.height = scroller().clientHeight;
  await nextTick();
  if (!root.value) return;
  const start = root.value.getBoundingClientRect().top;
  sections = [...root.value.querySelectorAll<HTMLElement>("section")].map((item) => {
    const box = item.getBoundingClientRect();
    return { key: item.id.slice(4), top: box.top - start, height: box.height };
  });
}
function jump(key: string) {
  const target = sections.find((item) => item.key === key);
  // 跳到这一幕演到一半的地方，直接看到效果。
  if (target) scroller().scrollTo({ top: target.top + (key === "hero" ? 0 : Math.max(0, target.height - size.height) * 0.4), behavior: still ? "auto" : "smooth" });
}

const WORD = "阳光花园";
const typed = ref(still ? WORD : "");
let frame = 0;
let last = 0;
let at = -1;
function tick(now: number) {
  frame = requestAnimationFrame(tick);
  const passed = now - (last || now);
  last = now;
  if (!sections.length) return;
  const scroll = scroller().scrollTop;
  // 滚轮是一格一格的，跟随时抹平。
  at = still || at < 0 || Math.abs(scroll - at) < 0.5 ? scroll : at + (scroll - at) * Math.min(1, passed / 60);
  const beats: Beat[] = ACTS.map((key) => {
    const { top, height } = sections.find((item) => item.key === key)!;
    return { enter: Math.min(1, Math.max(0, (at - top + size.height) / size.height)), stay: Math.min(1, Math.max(0, (at - top) / Math.max(1, height - size.height))) };
  });
  story?.draw(beats, now, size);
  chapter.value = sections.filter((item) => item.top <= scroll + 40).at(-1)?.key ?? "hero";
  for (const item of sections) if (scroll + size.height * 0.55 > item.top) seen.add(item.key);
  if (!still && beats[1].enter > 0) typed.value = WORD.slice(0, Math.round(Math.max(0, (beats[1].enter - 0.55) / 0.4) * WORD.length));
}
onMounted(async () => {
  // 滚动的是页面里的容器，得到焦点后翻页键才有效。
  root.value?.focus({ preventScroll: true });
  await measure();
  frame = requestAnimationFrame(tick);
  // 大图提前解码，滚到时不用等。
  for (const image of root.value?.querySelectorAll("img") ?? []) image.decode().catch(() => {});
  window.addEventListener("resize", measure);
});
onBeforeUnmount(() => {
  cancelAnimationFrame(frame);
  window.removeEventListener("resize", measure);
});

/** 登录后去的页面；空字符串表示留在当前地址，null 表示没有打开登录框。 */
const login = ref<string | null>(null);
const doc = ref<LegalKind | null>(null);
const route = useRoute();
const router = useRouter();
async function onDone(user: User | null) {
  if (!user) return;
  let target = login.value;
  // 从方案链接进来的继续打开该链接；其余的，还没有方案就直接去找户型。
  if (!target && ["/", "/plans"].includes(route.path)) {
    target = await api.listPlans().then(({ total }) => (total ? "/plans" : "/find"), () => "/plans");
  }
  try {
    if (target) await router.replace(target);
  } catch {
    // 登录已经成功，页面没加载出来由 App 提示重新加载。
  }
  signedIn(user);
}
</script>

<style scoped>
/* --g 是每一幕大字的边长，标题紧跟在大字下面。 */
.home { --ink: #3a2e27; --g: min(calc(var(--h) * 0.27), 19vw); --side: clamp(20px, 6vw, 96px); --top: calc(var(--h) * 0.3); position: relative; flex: none; color: var(--ink); outline: none; }
header { position: sticky; top: 0; z-index: 5; display: flex; align-items: center; gap: 12px; height: 76px; margin-bottom: -76px; padding: 0 clamp(18px, 4vw, 60px); pointer-events: none; transition: color 0.3s; }
header.light { color: #fff; }
header > * { pointer-events: auto; }
.mark :deep(.brand) { font-size: 20px; }
nav { position: absolute; left: 50%; display: flex; gap: 4px; transform: translateX(-50%); }
nav button { width: 38px; height: 38px; border-radius: 50%; font-size: 16px; font-weight: 600; }
nav button:hover { background: rgba(255, 255, 255, 0.35); }
nav button.on { background: var(--ink); color: #fff; }
.light nav button.on { background: #fff; color: var(--ink); }
.enter { height: 40px; padding: 0 16px; font-size: 15px; font-weight: 600; white-space: nowrap; }
.go { height: 40px; margin-left: auto; padding: 0 20px; border-radius: 20px; background: var(--ink); color: #fff; font-size: 15px; font-weight: 600; transition: opacity 0.25s, visibility 0.25s; }
.light .go { background: #fff; color: var(--ink); }
.go.hide { visibility: hidden; opacity: 0; }

.story { position: relative; }
.pin { position: sticky; top: 0; z-index: 1; height: var(--h); margin-bottom: calc(-1 * var(--h)); pointer-events: none; }
.pin :deep(.scene-3d-shell) { background: none; }
.pin :deep(.scene-3d-hud), .pin :deep(.scene-3d-fallback) { display: none; }
section { height: calc(var(--h) * 1.7); }
/* 大字在房子后面，标题在房子前面。 */
.frame, .over { position: sticky; top: 0; height: var(--h); overflow: hidden; }
.over { z-index: 2; margin-top: calc(-1 * var(--h)); pointer-events: none; }
.over button { pointer-events: auto; }
.char { width: var(--g); }
.frame .char { position: absolute; top: var(--top); left: var(--side); }
.say { position: absolute; top: calc(var(--top) + var(--g) + 30px); left: var(--side); }
h2 { font-size: clamp(22px, 2.3vw, 36px); font-weight: 650; line-height: 1.4; }
h2 span, .hero p span { display: inline-block; }

.glyph :deep(path) { stroke-dasharray: 1 1; stroke-dashoffset: 1; transition: stroke-dashoffset 0.5s cubic-bezier(0.3, 0, 0.2, 1) calc(var(--n) * 55ms); }
.on .glyph :deep(path) { stroke-dashoffset: 0; }

.hero { --g: min(6.4vw, calc(var(--h) * 0.13)); --gap: calc(var(--g) * 0.16); height: var(--h); background: #e8dbcc; }
.hero h1 { position: absolute; top: var(--top); left: var(--side); display: grid; gap: calc(var(--g) * 0.3); color: #5a4337; }
.hero h1 span { display: flex; gap: var(--gap); }
.hero h1 .glyph { width: var(--g); }
.lead { position: absolute; top: calc(var(--top) + var(--g) * 2.3 + 30px); left: var(--side); }
.hero p { max-width: 20.5em; color: var(--ink); font-size: clamp(16px, 1.45vw, 24px); font-weight: 500; line-height: 1.7; }
.big { margin-top: 32px; height: 54px; padding: 0 34px; border: 0; border-radius: 27px; font-size: 17px; font-weight: 600; }

.place .frame .char, .swap .frame .char { right: var(--side); left: auto; }
.place .say, .swap .say { right: var(--side); left: auto; text-align: right; }
.find { background: #f3eee6; }
.find .char { color: #b98f78; }
.place { background: #e9dfc8; }
.place .char { color: #b19a66; }
.wall { background: #cfd6d6; }
.wall .char { color: #788c92; }
.swap { background: #e4d2ca; }
.swap .char { color: #ab7f72; }
.look { background: #48545a; }
.look h2 { color: #fff; }
.look .char { color: #c6b793; }

.search { display: flex; align-items: center; gap: 12px; width: min(400px, 88vw); height: 56px; margin-top: 22px; padding: 0 20px; border-radius: 28px; background: #fff; box-shadow: 0 10px 28px rgba(70, 50, 35, 0.12); font-size: 17px; font-weight: 550; text-align: left; }
.search i { width: 2px; height: 22px; margin-left: -9px; background: var(--brand); animation: blink 1.1s steps(2) infinite; }
@keyframes blink { to { visibility: hidden; } }

.save { position: relative; z-index: 2; display: flex; align-items: flex-end; justify-content: space-between; height: auto; min-height: var(--h); padding: 100px var(--side) 0; overflow: hidden; background: #f3eee6; }
.save .char { color: #7f929b; }
.note { align-self: flex-start; flex: none; margin-top: calc(var(--top) - 100px); }
.note h2 { width: min-content; margin-top: 30px; }
.note h2 span { white-space: nowrap; }
.devices { position: relative; flex: none; width: min(960px, 58vw); }
.laptop { padding: 1.3%; border-radius: 20px 20px 0 0; background: #2b2623; box-shadow: 0 20px 50px rgba(58, 46, 39, 0.2); }
.laptop img { display: block; width: 100%; border-radius: 9px 9px 0 0; }
.phone { position: absolute; bottom: 2vw; left: -9%; width: 25%; padding: 1%; border-radius: 13% / 6.4%; background: #2b2623; box-shadow: 0 16px 36px rgba(58, 46, 39, 0.26); }
.phone img { display: block; width: 100%; border-radius: 11% / 5.2%; }

.end { position: relative; z-index: 2; height: var(--h); overflow: hidden; background: #2b353c; color: #f3e8d6; }
.end h2 { width: min-content; margin-top: 30px; color: inherit; }
.end h2 span { white-space: nowrap; }
.end .char { color: #d8b483; }
.last { position: absolute; top: var(--top); left: var(--side); }
/* 同一栋楼、同样的户型：别人家亮着灯，空着的那户用线条画出想要的样子。 */
.tower { position: absolute; top: calc(var(--h) * 0.09); left: 68%; width: min(calc(var(--h) * 0.72), 58vw); aspect-ratio: 1340 / 2027; color: #f3e2c3; transform: translateX(-50%); }
.tower::before { position: absolute; inset: 8% -45% 0; background: radial-gradient(closest-side, rgba(255, 222, 184, 0.07), rgba(255, 222, 184, 0)); content: ""; }
.tower > * { position: absolute; display: block; width: 100%; height: 100%; }
.tower path { stroke-width: 0.045; stroke-dasharray: 1 1; stroke-dashoffset: 1.02; transition: stroke-dashoffset 0.7s cubic-bezier(0.3, 0, 0.2, 1) calc(0.4s + var(--n) * 70ms); }
.on .tower path { stroke-dashoffset: 0; }
.last, .end footer { z-index: 2; }
footer { position: absolute; bottom: 18px; left: var(--side); display: flex; gap: 24px; font-size: 14px; opacity: 0.75; }

@media (max-aspect-ratio: 11/10) {
  .home { --g: min(31vw, calc(var(--h) * 0.155)); --side: 20px; --top: calc(var(--h) * 0.12); }
  header { height: 64px; margin-bottom: -64px; }
  nav { display: none; }
  .enter { padding: 0 10px; }
  .go { height: 38px; padding: 0 16px; }
  .say { top: calc(var(--top) + var(--g) + 16px); }
  h2 { font-size: clamp(21px, 5.6vw, 38px); }
  .find .say { right: var(--side); }
  .search { width: min(100%, 420px); height: 54px; margin-top: 14px; }
  .hero { --g: min(16vw, calc(var(--h) * 0.08)); }
  .lead { top: calc(var(--top) + var(--g) * 2.3 + 18px); right: var(--side); bottom: calc(5vh + env(safe-area-inset-bottom)); display: flex; flex-direction: column; justify-content: space-between; width: auto; }
  .hero p { font-size: clamp(15px, 4.25vw, 20px); line-height: 1.6; }
  .big { width: min(100%, 420px); margin: 0; }
  .save { flex-direction: column; align-items: stretch; padding: var(--top) var(--side) 0; }
  .note { margin: 0; }
  .note h2 { width: auto; margin-top: 16px; }
  .devices { width: 150%; margin: 44px 0 0 11%; }
  .end h2 { width: auto; margin-top: 16px; }
  .last { right: var(--side); bottom: calc(5vh + 34px + env(safe-area-inset-bottom)); display: flex; flex-direction: column; align-items: flex-start; }
  .last .big { margin-top: auto; }
  .end::after { position: absolute; inset: 62% 0 0; z-index: 1; background: linear-gradient(rgba(43, 53, 60, 0), #2b353c 82%); content: ""; }
  .tower { top: calc(var(--h) * 0.352); left: 50%; width: min(104vw, calc(var(--h) * 0.5)); }
  .tower path { stroke-width: 0.055; }
}
</style>
