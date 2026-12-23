<template>
  <div class="page">
    <div v-if="failure" class="failure">
      <p>{{ failure }}</p>
      <div>
        <button class="btn" @click="router.replace(floorPlanId ? '/find' : '/plans')">返回</button>
        <button v-if="retryable" class="btn primary" @click="load">重试</button>
      </div>
    </div>
    <div v-else-if="!draft" class="loading">
      <button class="icon-btn" aria-label="返回" @click="router.back()"><Icon name="back" /></button>
      <p role="status">{{ floorPlanId ? "正在打开户型" : "正在打开方案" }}</p>
    </div>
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
      @refresh-catalog="loadCatalog"
    >
      <template #leading>
        <button class="icon-btn" aria-label="返回我的方案" @click="router.push('/plans')"><Icon name="back" /></button>
      </template>
      <template #status>
        <span class="state">{{ unsaved ? "未保存" : "已保存" }}</span>
      </template>
    </PlanEditor>
  </div>
</template>

<script setup lang="ts">
import { computed, getCurrentInstance, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from "vue-router";
import { clone, createLayoutDraft, openLayoutDraft, type LayoutDraft } from "@tonycc/plan-editor";
import { PlanEditor } from "@tonycc/plan-editor-vue";
import { ApiError, api, type FurnitureCatalog, type PlanDocument } from "../api/client";
import { registerElements } from "../editor/elements";
import { ask, showToast } from "../feedback";
import { newId } from "../id";
import { planName } from "../planName";
import { errorText, signedOut, status, withSession } from "../session";
import Icon from "../ui/Icon.vue";

const props = defineProps<{ floorPlanId?: string; id?: string }>();
const router = useRouter();
registerElements(getCurrentInstance()!.appContext.app);

/* ---------- 打开 ---------- */
const draft = shallowRef<LayoutDraft | null>(null);
const catalog = shallowRef<FurnitureCatalog>({ items: [], assets_3d: [], url_expires_in_seconds: 900 });
const failure = ref("");
const retryable = ref(true);
/** 每次重新打开方案加 1，编辑器的选择和撤销历史随之重置。 */
const session = ref(0);
let savedId = "";
const version = ref<number | null>(null);
const savedText = ref("");
let loading = 0;

function start(next: LayoutDraft, nextVersion: number | null) {
  draft.value = next;
  version.value = nextVersion;
  savedText.value = JSON.stringify(next.document);
  session.value += 1;
  revision.value += 1;
}
const reopen = (document: PlanDocument) => openLayoutDraft({ document, keepEmptyRooms: true });

/** 没有目录时仍可用内置家具编辑。返回是否因会话过期而没有取到。 */
async function loadCatalog(): Promise<boolean> {
  try {
    catalog.value = await api.furnitureCatalog();
    return false;
  } catch (error) {
    return error instanceof ApiError && error.status === 401;
  }
}

async function openFloorPlan(floorPlanId: string): Promise<LayoutDraft | null> {
  const imported = await withSession(() => api.importFloorPlan(floorPlanId));
  if (!imported) return null;
  const { floor_plan: plan, structure_snapshot: snapshot } = imported;
  // 预设布局取不到时改为自动布置，不影响打开。
  const seed = await api.layoutSeed(snapshot.id).catch(() => null);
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
  const firstCatalog = loadCatalog();
  // 会话过期时，读取户型或方案会要求重新登录，之后再取一次目录。
  const catalogReady = async () => { if (await firstCatalog) await loadCatalog(); };
  try {
    if (props.floorPlanId) {
      const next = await openFloorPlan(props.floorPlanId);
      if (current !== loading) return;
      if (!next) return signedOut();
      savedId = newId();
      await catalogReady();
      if (current === loading) start(next, null);
    } else {
      const id = props.id!;
      const plan = await withSession(() => api.getPlan(id));
      if (current !== loading) return;
      if (!plan) return signedOut();
      savedId = id;
      await catalogReady();
      if (current === loading) start(reopen(plan.document), plan.version);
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
function save(): Promise<boolean> {
  active ??= submit().finally(() => { active = null; });
  return active;
}

async function submit(title?: string): Promise<boolean> {
  if (!draft.value) return false;
  saving.value = true;
  const document = clone(draft.value.document);
  let conflict: "missing" | "newer" | null = null;
  try {
    const saved = await withSession(() => api.savePlan(savedId, document, version.value), title);
    if (!saved) return false;
    version.value = saved.version;
    savedText.value = JSON.stringify(document);
    showToast("已保存");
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
      showToast(errorText(error), "error", { label: "重试", run: () => void save() });
      return false;
    }
  } finally {
    saving.value = false;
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
.loading, .failure { display: grid; flex: 1; place-items: center; align-content: center; gap: 20px; padding: 24px; text-align: center; }
.loading .icon-btn { position: absolute; top: 10px; left: 10px; }
.failure > div { display: flex; gap: 10px; }
.state { color: var(--muted); font-size: 13px; white-space: nowrap; }
</style>
