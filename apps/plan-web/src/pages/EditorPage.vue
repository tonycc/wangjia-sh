<template>
  <div class="page">
    <div v-if="failure" class="failure">
      <p>{{ failure }}</p>
      <div>
        <button class="btn" @click="router.replace(floorPlanId ? '/find' : '/plans')">返回</button>
        <button v-if="retryable" class="btn primary" @click="load">重试</button>
      </div>
    </div>
    <div v-else-if="!draft" class="editor-skeleton">
      <div class="sk-toolbar">
        <button class="icon-btn" aria-label="返回" @click="router.back()"><Icon name="back" /></button>
        <div class="sk-title">
          <strong v-if="preview">{{ preview.name }}</strong>
          <span v-else class="sk-bar sk-bar-title" />
          <span v-if="preview?.spec" class="sk-spec">{{ preview.spec }}</span>
        </div>
        <div class="sk-actions" aria-hidden="true">
          <span class="sk-pill" />
          <span class="sk-pill sk-pill-wide" />
          <span class="sk-pill sk-pill-primary" />
        </div>
      </div>
      <div class="sk-stage">
        <aside class="sk-panel" aria-hidden="true">
          <span class="sk-bar sk-bar-heading" />
          <span class="sk-block" />
          <span class="sk-bar sk-bar-sub" />
          <div class="sk-grid">
            <span class="sk-cell" />
            <span class="sk-cell" />
            <span class="sk-cell" />
            <span class="sk-cell" />
          </div>
        </aside>
        <div class="sk-canvas">
          <div class="sk-card">
            <div class="sk-figure">
              <PlanThumb v-if="preview?.thumbnailUrl" class="sk-thumb" :src="preview.thumbnailUrl" :alt="preview.name" />
              <div v-else class="sk-blueprint" aria-hidden="true">
                <span class="sk-room sk-room-a" />
                <span class="sk-room sk-room-b" />
                <span class="sk-room sk-room-c" />
                <span class="sk-room sk-room-d" />
              </div>
              <div class="sk-scan" aria-hidden="true" />
            </div>
            <div class="sk-status">
              <span class="sk-dot" aria-hidden="true" />
              <p role="status">{{ loadingStage }}</p>
            </div>
          </div>
        </div>
      </div>
    </div>
    <RenderStudio
      v-else-if="renderMode"
      :document="draft.document"
      :catalog="catalog"
      :user-plan-id="currentPlanId"
      @back="closeStudio"
    />
    <PlanEditor
      v-else
      :key="session"
      :draft="draft"
      :catalog="catalog"
      :revision="revision"
      :saving="saving"
      save-text="保存"
      @change="touch"
      @save="save()"
      @refresh-catalog="loadCatalog(true)"
    >
      <template #leading>
        <button class="icon-btn" aria-label="返回我的方案" @click="router.push('/plans')"><Icon name="back" /></button>
      </template>
      <template #status>
        <span class="state">{{ unsaved ? "未保存" : "已保存" }}</span>
      </template>
      <template #actions>
        <button type="button" class="btn primary render-entry-btn" @click="openStudio">
          生成效果图
        </button>
      </template>
    </PlanEditor>
  </div>
</template>

<script setup lang="ts">
import { computed, getCurrentInstance, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from "vue-router";
import { clone, createLayoutDraft, openLayoutDraft, type LayoutDraft } from "@tonycc/plan-editor";
import { PlanEditor } from "@tonycc/plan-editor-vue";
import { ApiError, api, type FurnitureCatalog, type PlanDocument } from "../api/client";
import { registerElements } from "../editor/elements";
import RenderStudio from "../editor/RenderStudio.vue";
import { getCachedCatalog, getOpeningPreview, loadFurnitureCatalog, setOpeningPreview, type OpeningPreview } from "../editor/preload";
import { ask, showToast } from "../feedback";
import { newId } from "../id";
import { planName } from "../planName";
import { errorText, signedOut, status, withSession } from "../session";
import Icon from "../ui/Icon.vue";
import PlanThumb from "../ui/PlanThumb.vue";

const props = defineProps<{ floorPlanId?: string; id?: string }>();
const route = useRoute();
const router = useRouter();
registerElements(getCurrentInstance()!.appContext.app);

/* ---------- 打开 ---------- */
const EMPTY_CATALOG: FurnitureCatalog = { items: [], assets_3d: [], url_expires_in_seconds: 900 };
const draft = shallowRef<LayoutDraft | null>(null);
const catalog = shallowRef<FurnitureCatalog>(getCachedCatalog() ?? EMPTY_CATALOG);
const preview = shallowRef<OpeningPreview | null>(getOpeningPreview(props.floorPlanId));
const loadingStage = ref(props.floorPlanId ? "正在获取户型结构…" : "正在打开方案…");
const failure = ref("");
const retryable = ref(true);
/** 每次重新打开方案加 1，编辑器的选择和撤销历史随之重置。 */
const session = ref(0);
const renderMode = ref(route.query.studio === "1");
let savedId = "";

async function openStudio() {
  if (version.value === null) {
    const ok = await save();
    if (!ok) return;
  }
  renderMode.value = true;
  if (route.query.studio !== "1") {
    const targetPath = savedId ? `/plans/${savedId}` : route.path;
    void router.replace({ path: targetPath, query: { ...route.query, studio: "1" } });
  }
}

function closeStudio() {
  renderMode.value = false;
  if (route.query.studio !== undefined) {
    const { studio: _removed, ...rest } = route.query;
    void router.replace({ path: route.path, query: rest });
  }
}

watch(
  () => route.query.studio,
  (val) => {
    renderMode.value = val === "1";
  },
);
const currentPlanId = computed(() => savedId || props.id || null);
const version = ref<number | null>(null);
const savedText = ref("");
let loading = 0;

function start(next: LayoutDraft, nextVersion: number | null) {
  draft.value = next;
  version.value = nextVersion;
  savedText.value = JSON.stringify(next.document);
  session.value += 1;
  revision.value += 1;
  setOpeningPreview(null);
}
const reopen = (document: PlanDocument) => openLayoutDraft({ document, keepEmptyRooms: true });

/** 没有目录时仍可用内置家具编辑。返回是否因会话过期而没有取到。 */
async function loadCatalog(force = false): Promise<boolean> {
  try {
    catalog.value = await loadFurnitureCatalog(force);
    return false;
  } catch (error) {
    return error instanceof ApiError && error.status === 401;
  }
}

async function openFloorPlan(floorPlanId: string): Promise<LayoutDraft | null> {
  loadingStage.value = "正在获取户型结构…";
  const imported = await withSession(() => api.importFloorPlan(floorPlanId));
  if (!imported) return null;
  const { floor_plan: plan, structure_snapshot: snapshot } = imported;
  // 预设布局取不到时改为自动布置，不影响打开。
  loadingStage.value = "正在匹配空间布局…";
  const seed = await api.layoutSeed(snapshot.id).catch(() => null);
  loadingStage.value = "正在生成平面图…";
  return createLayoutDraft({
    snapshot,
    planId: plan.source_plan_id,
    name: planName(plan).slice(0, 128) || "我的家",
    saved: seed,
    version: null,
    structureSnapshotId: snapshot.id,
    keepEmptyRooms: true,
  });
}

async function load() {
  const current = ++loading;
  failure.value = "";
  draft.value = null;
  preview.value = getOpeningPreview(props.floorPlanId);
  loadingStage.value = props.floorPlanId ? "正在获取户型结构…" : "正在打开方案…";
  // 家具目录后台拉取，不阻塞首屏 2D 户型渲染；会话过期重新登录后再补拉一次。
  const firstCatalog = loadCatalog();
  const refreshCatalogAfterLogin = () => {
    void firstCatalog.then((expired) => {
      if (expired && current === loading) return loadCatalog(true);
    });
  };
  try {
    if (props.floorPlanId) {
      const next = await openFloorPlan(props.floorPlanId);
      if (current !== loading) return;
      if (!next) return signedOut();
      savedId = newId();
      start(next, null);
      refreshCatalogAfterLogin();
      // 用户查看过的新户型立即静默自动保存，确保我的方案/会话/效果图始终可回溯。
      void save({ silent: true });
    } else {
      const id = props.id!;
      const plan = await withSession(() => api.getPlan(id));
      if (current !== loading) return;
      if (!plan) return signedOut();
      savedId = id;
      start(reopen(plan.document), plan.version);
      refreshCatalogAfterLogin();
    }
  } catch (error) {
    if (current !== loading) return;
    failure.value = error instanceof ApiError || !(error instanceof Error) ? errorText(error) : "这个户型的数据不完整，暂时无法打开";
    retryable.value = !(error instanceof ApiError) || ![404, 429].includes(error.status);
  }
}

/* ---------- 修改与保存 ---------- */
const revision = ref(0);
/** 编辑器内的改动次数，只用来重新判断是否有未保存的修改。 */
const changes = ref(0);
const touch = () => { changes.value += 1; };
const dirty = computed(() => (void changes.value, void revision.value, Boolean(draft.value) && JSON.stringify(draft.value!.document) !== savedText.value));
const unsaved = computed(() => dirty.value || version.value === null);
const saving = ref(false);

/** 进行中的保存，包括其间的重新登录和冲突处理。 */
let active: Promise<boolean> | null = null;
function save(options?: { silent?: boolean }): Promise<boolean> {
  active ??= submit(undefined, options?.silent).finally(() => { active = null; });
  return active;
}

async function submit(title?: string, silent = false): Promise<boolean> {
  if (!draft.value) return false;
  if (!silent) saving.value = true;
  const document = clone(draft.value.document);
  let conflict: "missing" | "newer" | null = null;
  try {
    const saved = await withSession(() => api.savePlan(savedId, document, version.value), title);
    if (!saved) return false;
    version.value = saved.version;
    savedText.value = JSON.stringify(document);
    if (!silent) showToast("已保存");
    // 正在离开时不换地址，否则会取消进行中的跳转。
    if (props.id !== savedId && !leaving) {
      leaving = true;
      await router.replace(`/plans/${savedId}`);
      leaving = false;
    }
    return true;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) conflict = "missing";
    else if (error instanceof ApiError && error.status === 409) conflict = "newer";
    else {
      if (!silent) showToast(errorText(error), "error", { label: "重试", run: () => void save() });
      return false;
    }
  } finally {
    if (!silent) saving.value = false;
  }
  return conflict === "missing" ? resolveMissing() : resolveNewer();
}

function saveAsNew(suffix = ""): Promise<boolean> {
  savedId = newId();
  version.value = null;
  if (suffix) {
    draft.value!.rename(`${draft.value!.document.name.slice(0, 128 - suffix.length)}${suffix}`);
    revision.value += 1;
  }
  return submit();
}

/** 换了手机号登录，或方案已在别处删除。 */
async function resolveMissing(): Promise<boolean> {
  const choice = await ask("当前账号中没有这份方案", undefined, [
    { value: "copy", label: "另存为新方案", tone: "primary" },
    { value: "switch", label: "换回原来的手机号" },
  ]);
  if (choice === "copy") return saveAsNew();
  if (choice !== "switch") return false;
  // 只清除会话，不离开编辑页；保存时会要求重新登录。
  await api.logout().catch(() => undefined);
  return submit("用原来的手机号登录");
}

async function resolveNewer(): Promise<boolean> {
  const choice = await ask("这份方案在别处保存过", undefined, [
    { value: "copy", label: "把我的修改另存为新方案", tone: "primary" },
    { value: "latest", label: "放弃我的修改，载入最新版本" },
  ]);
  if (choice === "copy") return saveAsNew(" 副本");
  if (choice === "latest") {
    try {
      const plan = await withSession(() => api.getPlan(savedId));
      if (plan) start(reopen(plan.document), plan.version);
    } catch (error) {
      showToast(errorText(error), "error");
    }
  }
  return false;
}

/* ---------- 离开 ---------- */
/** 正在更换地址、在离开途中保存，或已经离开；此时保存完不再换地址。 */
let leaving = false;

async function confirmLeave(): Promise<boolean> {
  if (leaving) return true;
  if (active) {
    // 等进行中的保存结束，再看还有没有未保存的修改。
    leaving = true;
    await active;
    leaving = false;
  }
  if (!dirty.value || status.value !== "in") return true;
  const choice = await ask("修改还没有保存", undefined, [
    { value: "save", label: "保存并离开", tone: "primary" },
    { value: "drop", label: "不保存" },
  ]);
  if (choice === "drop") return true;
  if (choice !== "save") return false;
  leaving = true;
  const saved = await save();
  leaving = false;
  return saved;
}
onBeforeRouteLeave(confirmLeave);
onBeforeRouteUpdate(confirmLeave);
// 地址直接换成另一份方案（如浏览器历史）时重新打开；首次保存换地址不算。
watch(() => [props.id, props.floorPlanId], ([id]) => {
  if (id !== savedId) void load();
});

function onUnload(event: BeforeUnloadEvent) {
  if (dirty.value) event.preventDefault();
}
function onKey(event: KeyboardEvent) {
  if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "s") return;
  event.preventDefault();
  if (unsaved.value && !document.querySelector("[role=dialog]")) void save();
}
onMounted(() => {
  window.addEventListener("beforeunload", onUnload);
  window.addEventListener("keydown", onKey);
  void load();
});
onBeforeUnmount(() => {
  leaving = true;
  loading += 1;
  window.removeEventListener("beforeunload", onUnload);
  window.removeEventListener("keydown", onKey);
});
</script>

<style scoped>
.page { display: flex; flex: 1; flex-direction: column; min-height: 0; }
.failure { display: grid; flex: 1; place-items: center; align-content: center; gap: 20px; padding: 24px; text-align: center; }
.failure > div { display: flex; gap: 10px; }
.state { color: var(--muted); font-size: 13px; white-space: nowrap; }
.render-entry-btn { height: 28px; padding: 0 12px; border-radius: 6px; font-size: 13px; }

.editor-skeleton { display: flex; flex: 1; flex-direction: column; min-height: 0; background: var(--paper); }
.sk-toolbar { display: flex; flex: none; align-items: center; gap: 12px; height: 54px; padding: 0 14px; background: #fff; border-bottom: 1px solid var(--line); }
.sk-title { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.sk-title strong { overflow: hidden; color: var(--ink); font-size: 15px; font-weight: 650; text-overflow: ellipsis; white-space: nowrap; }
.sk-spec { flex: none; color: var(--muted); font-size: 13px; }
.sk-actions { display: flex; align-items: center; gap: 8px; margin-left: auto; }
.sk-pill { width: 64px; height: 28px; border-radius: 8px; background: var(--paper); animation: sk-pulse 1.3s ease-in-out infinite alternate; }
.sk-pill-wide { width: 108px; }
.sk-pill-primary { width: 58px; background: var(--tint); }

.sk-stage { display: flex; flex: 1; min-height: 0; }
.sk-canvas { display: grid; flex: 1; place-items: center; padding: 24px; }
.sk-card { display: flex; flex-direction: column; align-items: center; gap: 18px; width: min(360px, 100%); }
.sk-figure { position: relative; display: grid; place-items: center; width: 100%; aspect-ratio: 4 / 3; overflow: hidden; padding: 22px; border: 1px solid var(--line); border-radius: 16px; background: #fff; box-shadow: 0 10px 30px rgba(44, 38, 32, 0.06); }
.sk-thumb { width: 100%; height: 100%; object-fit: contain; opacity: 0.72; }
.sk-blueprint { display: grid; grid-template-columns: 1.2fr 1fr; grid-template-rows: 1.1fr 1fr; gap: 8px; width: 72%; height: 74%; }
.sk-room { border: 2px solid var(--line); border-radius: 6px; background: var(--paper); animation: sk-pulse 1.3s ease-in-out infinite alternate; }
.sk-room-b { animation-delay: 0.15s; }
.sk-room-c { animation-delay: 0.3s; }
.sk-room-d { animation-delay: 0.45s; }
.sk-scan { position: absolute; inset: 0; background: linear-gradient(110deg, transparent 25%, rgba(208, 110, 68, 0.14) 50%, transparent 75%); transform: translateX(-100%); animation: sk-scan 1.6s ease-in-out infinite; pointer-events: none; }

.sk-status { display: inline-flex; align-items: center; gap: 8px; color: var(--text); font-size: 14px; font-weight: 550; }
.sk-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent); animation: sk-pulse 0.9s ease-in-out infinite alternate; }

.sk-panel { display: flex; flex: none; flex-direction: column; gap: 14px; width: 264px; padding: 18px; background: #fff; border-right: 1px solid var(--line); }
.sk-bar { display: block; height: 16px; border-radius: 6px; background: var(--paper); animation: sk-pulse 1.3s ease-in-out infinite alternate; }
.sk-bar-title { width: 140px; height: 18px; }
.sk-bar-heading { width: 48%; height: 18px; }
.sk-bar-sub { width: 36%; margin-top: 6px; }
.sk-block { height: 84px; border-radius: 10px; background: var(--paper); animation: sk-pulse 1.3s ease-in-out infinite alternate; }
.sk-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; }
.sk-cell { height: 78px; border-radius: 10px; background: var(--paper); animation: sk-pulse 1.3s ease-in-out infinite alternate; }

@keyframes sk-pulse { to { opacity: 0.48; } }
@keyframes sk-scan { to { transform: translateX(100%); } }
@media (max-width: 900px) {
  .sk-panel, .sk-actions { display: none; }
}
</style>
