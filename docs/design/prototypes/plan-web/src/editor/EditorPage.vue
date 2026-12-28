<template>
  <div class="editor">
    <header class="bar">
      <button class="icon-btn" aria-label="返回我的方案" @click="go('/plans')"><Icon name="back" /></button>
      <input v-if="draft && !phone" id="plan-title" class="name" :value="name" maxlength="30" aria-label="方案名称" @change="rename(($event.target as HTMLInputElement).value)" @keydown.enter="!$event.isComposing && ($event.target as HTMLInputElement).blur()" />
      <span v-if="draft && !phone" class="state">{{ unsaved ? "未保存" : "已保存" }}</span>
      <div v-if="draft" class="segment view">
        <button :class="{ on: view === '2d' }" @click="setView('2d')">2D</button>
        <button :class="{ on: view === '3d' }" @click="setView('3d')">3D</button>
      </div>
      <div v-if="draft" class="right">
        <button class="icon-btn" aria-label="撤销" :disabled="!canUndo" @click="travel('undo')"><Icon name="undo" /></button>
        <button class="icon-btn" aria-label="重做" :disabled="!canRedo" @click="travel('redo')"><Icon name="redo" /></button>
        <button v-if="!phone" class="btn small render-trigger" @click="openRenderStudio">
          <Icon name="spark" :size="15" />AI 效果图<span v-if="renderCount" class="render-badge">{{ renderCount }}</span>
        </button>
        <button class="btn primary small" :disabled="saving || !unsaved" @click="save()">{{ saving ? "保存中" : "保存" }}</button>
      </div>
    </header>

    <div v-if="failure" class="failure">
      <p>{{ failure }}</p>
      <div><button class="btn" @click="go(planId ? '/find' : '/plans')">返回</button><button v-if="retryable" class="btn primary" @click="load">重试</button></div>
    </div>
    <div v-else-if="!draft" class="loading" :class="{ importing: planId }">
      <PlanFigure v-if="planId && shell" :document="arranged ?? shell" :furnished="Boolean(arranged)" />
      <p role="status">{{ planId ? (arranged ? "正在布置家具" : "正在打开户型") : "正在打开方案" }}</p>
    </div>

    <div v-else class="body">
      <aside v-if="!phone" class="left">
        <div v-if="view === '2d'" class="segment modes">
          <button :class="{ on: mode === 'furniture' }" @click="setMode('furniture')">家具</button>
          <button :class="{ on: mode === 'wall' }" @click="setMode('wall')">墙体</button>
        </div>
        <Catalog v-if="mode === 'furniture'" :entries="entries" :active="placing?.id ?? null" @pick="startPlacing" />
        <WallTools v-else v-model="penStyle" :drawing="drawing" @toggle="toggleDrawing" />
      </aside>

      <section class="work">
        <Canvas2D
          v-if="view === '2d'"
          ref="canvas"
          :draft="draft"
          :revision="revision"
          :structure-revision="structureRevision"
          :mode="mode"
          :selection="selection"
          :placing="placing"
          :pen="drawing ? penStyle : null"
          :issues="issueIds"
          :insets="insets"
          :coarse="phone"
          :card="phone ? 0 : 310"
          @select="select"
          @change="revision += 1"
          @settle="settle"
          @place="place($event)"
          @draw="draw"
          @move-wall="(id, offset) => shiftWall(id, () => draft!.kernel.moveWall(id, offset))"
          @move-end="(id, end, point) => shiftWall(id, () => draft!.kernel.moveWallEndpoint(id, end, point))"
        />
        <PlanScene3D
          v-else-if="scene"
          class="scene"
          :class="{ shortened: phone && drawer }"
          :style="{ height: phone && drawer ? `calc(100% - ${drawerHeight - 18}px)` : '100%' }"
          :scene-data="scene"
          :selected-id="selection?.kind === 'furniture' ? selection.id : null"
          :selected-wall-room-id="selection?.kind === 'room' ? selection.id : null"
          :placing="placing3D"
          :move-target="(id, point) => draft!.kernel.moveTarget(id, point)"
          :place-at="placeAt3D"
          :wall-mount-at="(point, size) => draft!.kernel.wallMountAt(point, size)"
          @select="select($event ? { kind: 'furniture', id: $event } : null)"
          @select-wall="select({ kind: 'room', id: $event })"
          @move="move3D"
          @place="place"
        />

        <div class="notices">
          <div v-if="placing || drawing" class="notice">
            <span>{{ drawing ? "按住拖动，画出一面墙" : `点${isWallMounted({ categoryId: placing!.semanticCategory }) ? "墙面" : "房间"}放置「${placing!.label}」` }}</span>
            <button aria-label="取消" @click="stopTools"><Icon name="close" :size="18" /></button>
          </div>
          <button v-else-if="issueIds.size" class="notice warn" @click="nextIssue"><Icon name="warn" :size="18" />{{ issueIds.size }} 件家具需要调整</button>
        </div>

        <div v-if="view === '2d'" class="zoom">
          <button aria-label="缩小" @click="canvas?.zoom(1 / 1.25)"><Icon name="minus" :size="18" /></button>
          <button aria-label="适应窗口" @click="canvas?.fit()"><Icon name="fit" :size="18" /></button>
          <button aria-label="放大" @click="canvas?.zoom(1.25)"><Icon name="plus" :size="18" /></button>
        </div>

        <aside v-if="!phone && selection" class="side">
          <Inspector v-bind="inspector" @close="select(null)" @rotate="rotate" @duplicate="duplicate" @remove="remove" @replace="replace" @select-wall="select({ kind: 'wall', id: $event })" />
        </aside>
      </section>

      <template v-if="phone">
        <section v-if="drawer" class="drawer" :style="{ height: `${drawerHeight}px` }">
          <header><h2>{{ drawerTitle }}</h2><button class="icon-btn" aria-label="收起" @click="drawer = null"><Icon name="down" /></button></header>
          <Catalog v-if="drawer === 'catalog'" :entries="entries" :active="null" @pick="startPlacing" />
          <WallTools v-else-if="drawer === 'pen'" v-model="penStyle" :drawing="drawing" @toggle="toggleDrawing" />
          <Inspector v-else v-bind="inspector" :section="drawer" @replace="replace" @select-wall="select({ kind: 'wall', id: $event })" />
        </section>
        <nav class="dock">
          <button v-for="action in dock" :key="action.label" :class="{ on: action.on }" @click="action.run()"><Icon :name="action.icon" :size="22" />{{ action.label }}</button>
        </nav>
      </template>
    </div>

    <RenderStudio
      v-if="studioOpen && draft && studioScene"
      :plan-id="savedId"
      :plan-name="name"
      :city-default="planCity"
      :document="draft.document"
      :scene-data="studioScene"
      :phone="phone"
      @close="studioOpen = false"
      @updated="renderRevision += 1"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { clone, defaultElevation, isWallMounted, type WallMountIssueKind } from "@tonycc/plan-editor";
import PlanScene3D from "@plan-editor-vue/PlanScene3D.vue";
import { buildFurnitureCatalog, type FurnitureCatalogEntry } from "@plan-editor-vue/furnitureCatalog";
import { WINDOW_CURTAIN_ID_PREFIX, buildPlanScene3DData, type PlacingItem } from "@plan-editor-vue/planScene3d";
import { ask, errorText, go, screen, setGuard, showToast, signedIn, withSession } from "../app";
import { layoutPlan, openDraft, type PlanDocument, type PlanDraft } from "../draft";
import { newId } from "../id";
import { ApiError, floorPlan, getPlan, importPlan, listRenderJobs, logout, savePlan, shellOf, snapshotOf } from "../server";
import Icon, { type IconName } from "../ui/Icon.vue";
import PlanFigure from "../ui/PlanFigure.vue";
import Canvas2D from "./Canvas2D.vue";
import Catalog from "./Catalog.vue";
import Inspector, { type Section, type SelectedItem } from "./Inspector.vue";
import RenderStudio from "./RenderStudio.vue";
import WallTools from "./WallTools.vue";
import type { Insets, Mode, Selection, WallPen } from "./types";

interface Point { x: number; y: number }

const props = defineProps<{ planId?: string; id?: string }>();
const emit = defineEmits<{ saved: [id: string] }>();

const phone = computed(() => screen.width < 768);
const entries = buildFurnitureCatalog([]);
const entryLabels = new Map(entries.map((entry) => [`${entry.semanticCategory}|${entry.presetId}`, entry.label]));

/* ---------- 打开 ---------- */
const draft = shallowRef<PlanDraft | null>(null);
const shell = shallowRef<PlanDocument | null>(null);
const arranged = shallowRef<PlanDocument | null>(null);
const failure = ref("");
const retryable = ref(true);
let savedId = props.id ?? newId();
const version = ref<number | null>(null);
const savedText = ref("");
const revision = ref(0);
const structureRevision = ref(0);
let alive = true;

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function start(document: PlanDocument, nextVersion: number | null) {
  draft.value = openDraft(snapshotOf(document.source.kujialePlanId), document);
  version.value = nextVersion;
  savedText.value = JSON.stringify(draft.value.document);
  selection.value = null;
  structureRevision.value += 1;
  revision.value += 1;
}
async function load() {
  failure.value = "";
  arranged.value = null;
  try {
    if (props.planId) {
      const plan = floorPlan(props.planId);
      if (!plan) throw new ApiError(404, "找不到这个户型");
      shell.value = shellOf(props.planId);
      if ((await withSession(() => importPlan(props.planId!).then(() => true))) === null) {
        signedIn.value = false;
        return;
      }
      const document = layoutPlan(snapshotOf(props.planId), props.planId, `${plan.community} ${plan.name}`);
      arranged.value = document;
      await wait(1100);
      if (alive) start(document, null);
    } else {
      const plan = await withSession(() => getPlan(props.id!));
      if (!plan) {
        signedIn.value = false;
        return;
      }
      if (alive) start({ ...plan.document, name: plan.name }, plan.version);
    }
  } catch (error) {
    failure.value = errorText(error);
    retryable.value = !(error instanceof ApiError) || ![404, 429].includes(error.status);
  }
}

/* ---------- 修改 ---------- */
const canUndo = computed(() => (void revision.value, Boolean(draft.value?.canUndo())));
const canRedo = computed(() => (void revision.value, Boolean(draft.value?.canRedo())));
const name = computed(() => (void revision.value, draft.value?.document.name ?? ""));

/** 执行一次可撤销的修改；返回 false 或 null 表示内核拒绝。 */
function edit(run: () => unknown, structural = false, refused = "这里放不下"): boolean {
  const current = draft.value!;
  current.begin();
  const result = run();
  if (result === false || result === null) {
    current.cancel();
    showToast(refused, "error");
  } else {
    current.end();
  }
  if (structural) structureRevision.value += 1;
  revision.value += 1;
  return result !== false && result !== null;
}
function settle() {
  draft.value!.end();
  revision.value += 1;
}
function travel(direction: "undo" | "redo") {
  if (!draft.value?.[direction]()) return;
  structureRevision.value += 1;
  revision.value += 1;
  const { document } = draft.value;
  const picked = selection.value;
  if (!picked) return;
  const pool = { furniture: document.furniture, wall: document.walls, room: document.rooms }[picked.kind];
  if (!(picked.id in pool)) selection.value = null;
}
function rename(value: string) {
  const next = value.trim();
  if (next) edit(() => { draft.value!.document.name = next; });
  else revision.value += 1;
}

/* ---------- 选择与工具 ---------- */
const view = ref<"2d" | "3d">("2d");
const mode = ref<Mode>("furniture");
const selection = ref<Selection>(null);
const placing = shallowRef<FurnitureCatalogEntry | null>(null);
const drawing = ref(false);
const penStyle = ref<WallPen>({ structure: "partition", thickness: 120 });
const canvas = ref<InstanceType<typeof Canvas2D> | null>(null);
const drawer = ref<"catalog" | "pen" | Section | null>(null);

function select(next: Selection) {
  const changed = next?.id !== selection.value?.id;
  selection.value = next;
  if (changed && drawer.value) drawer.value = null;
}
function stopTools() {
  placing.value = null;
  drawing.value = false;
}
function setMode(next: Mode) {
  if (mode.value === next) return;
  mode.value = next;
  stopTools();
  select(null);
}
function setView(next: "2d" | "3d") {
  if (view.value === next) return;
  setMode("furniture");
  stopTools();
  if (selection.value?.id.startsWith(WINDOW_CURTAIN_ID_PREFIX)) select(null);
  drawer.value = null;
  view.value = next;
}
function startPlacing(entry: FurnitureCatalogEntry) {
  const same = placing.value?.id === entry.id;
  select(null);
  drawer.value = null;
  placing.value = same ? null : entry;
}
function toggleDrawing() {
  drawing.value = !drawing.value;
  drawer.value = null;
  if (drawing.value) select(null);
}

/* ---------- 家具 ---------- */
const footprint = (entry: FurnitureCatalogEntry) => ({ width: entry.defaultWidth, depth: entry.defaultDepth, height: entry.defaultHeight });

function place(point: Point | null, elevation?: number) {
  const entry = placing.value;
  if (!entry) return;
  const onWall = isWallMounted({ categoryId: entry.semanticCategory });
  if (!point || (!onWall && !draft.value!.kernel.roomAt(point))) {
    showToast(onWall ? "请点在墙面上" : "请点在房间里", "error");
    return;
  }
  let id: string | null = null;
  const placed = edit(() => (id = draft.value!.kernel.add(entry.semanticCategory, point, { ...footprint(entry), presetId: entry.presetId, elevation })), false, onWall ? "附近没有墙面" : "这里放不下");
  if (!placed || !id) return;
  placing.value = null;
  select({ kind: "furniture", id });
}
const rotate = () => edit(() => draft.value!.kernel.rotate(selection.value!.id, 90));
function duplicate() {
  let id: string | null = null;
  if (edit(() => (id = draft.value!.kernel.duplicate(selection.value!.id))) && id) select({ kind: "furniture", id });
}
async function remove() {
  const picked = selection.value;
  if (!picked) return;
  if (picked.kind === "furniture") {
    if (!(picked.id in draft.value!.document.furniture)) return;
    edit(() => draft.value!.kernel.remove(picked.id));
    select(null);
    return;
  }
  if (picked.kind !== "wall") return;
  const { kernel, document } = draft.value!;
  const bearing = document.walls[picked.id].structure === "load_bearing";
  const openings = kernel.wallOpenings(picked.id).length;
  if (bearing || openings) {
    const text = [bearing && "这是承重墙，实际装修中不能拆。", openings && `墙上的 ${openings} 个门窗会一起删除。`].filter(Boolean).join("");
    if (!(await ask("拆除这面墙？", text, [{ value: "remove", label: "拆除", tone: "danger" }]))) return;
  }
  if (edit(() => kernel.removeWall(picked.id), true, "这面墙不能拆除")) select(null);
}
function replace(entry: FurnitureCatalogEntry) {
  const target = item.value;
  if (!target || (target.presetId === entry.presetId && target.categoryId === entry.semanticCategory)) return;
  const { kernel } = draft.value!;
  if (!target.virtual) {
    edit(() => kernel.replace(target.id, { categoryId: entry.semanticCategory, presetId: entry.presetId, ...footprint(entry) }));
    return;
  }
  // 窗户自带的窗帘换款后才写入方案；换成其他窗帘时尺寸跟随窗户。
  const node = virtualNode.value!;
  let id: string | null = null;
  const size = entry.semanticCategory === target.categoryId ? { width: target.width, depth: target.depth, height: target.height } : footprint(entry);
  const done = edit(() => (id = kernel.add(entry.semanticCategory, { x: node.planXMm!, y: node.planYMm! }, { presetId: entry.presetId, ...size, rotation: node.planRotationDeg ?? 0 })));
  if (done && id) select({ kind: "furniture", id });
}

/* ---------- 墙体 ---------- */
function draw(a: Point, b: Point) {
  let id: string | null = null;
  if (edit(() => (id = draft.value!.kernel.addWall(a, b, penStyle.value)), true, "这面墙太短") && id && !phone.value) selection.value = null;
}
async function shiftWall(id: string, run: () => string | null) {
  if (draft.value!.document.walls[id].structure === "load_bearing"
    && !(await ask("移动承重墙？", "实际装修中承重墙不能移动。", [{ value: "move", label: "移动", tone: "danger" }]))) return;
  let next: string | null = null;
  if (edit(() => (next = run()), true, "墙不能移到这里，会碰到门窗或别的房间") && next) selection.value = { kind: "wall", id: next };
}

/* ---------- 3D ---------- */
const outsideIds = computed(() => {
  void revision.value;
  const current = draft.value;
  return new Set(current ? Object.entries(current.document.furniture).filter(([, item]) => !current.kernel.roomAt(item)).map(([id]) => id) : []);
});
const scene = computed(() => {
  void revision.value;
  return draft.value && view.value === "3d" ? buildPlanScene3DData(draft.value.document, { outsideFurnitureIds: outsideIds.value }) : null;
});
const studioOpen = ref(false);
const renderRevision = ref(0);
const studioScene = computed(() => {
  void revision.value;
  return draft.value && studioOpen.value
    ? buildPlanScene3DData(draft.value.document, { outsideFurnitureIds: outsideIds.value })
    : null;
});
const renderCount = computed(() => (void renderRevision.value, listRenderJobs(savedId).length));
const planCity = computed(() => (draft.value ? floorPlan(draft.value.document.source.kujialePlanId)?.city : undefined));
function openRenderStudio() {
  stopTools();
  select(null);
  drawer.value = null;
  studioOpen.value = true;
}
const virtualNode = computed(() => scene.value?.furniture.find((node) => node.isVirtualWindowCurtain && node.id === selection.value?.id) ?? null);
const placing3D = computed<PlacingItem | null>(() => placing.value && { ...footprint(placing.value), isWallMounted: isWallMounted({ categoryId: placing.value.semanticCategory }) });
const placeAt3D = (point: Point) => {
  const entry = placing.value;
  return entry && draft.value!.kernel.placeAt(point, { categoryId: entry.semanticCategory, width: entry.defaultWidth, depth: entry.defaultDepth, rotation: 0 });
};
function move3D(id: string, point: Point, elevation?: number) {
  if (!(id in draft.value!.document.furniture)) return;
  select({ kind: "furniture", id });
  edit(() => {
    draft.value!.kernel.move(id, point.x, point.y);
    if (elevation !== undefined) draft.value!.kernel.setElevation(id, elevation);
  });
}

/* ---------- 提示与面板 ---------- */
const ISSUE_TEXT: Record<WallMountIssueKind, string> = { detached: "没有靠墙", opening: "挡住了门窗", beam: "碰到了梁", overflow: "超出墙面", overlap: "和其他墙饰重叠" };
const issues = computed(() => {
  void revision.value;
  const map = new Map<string, string>([...outsideIds.value].map((id) => [id, "在房间外"]));
  for (const issue of draft.value?.kernel.wallMountIssues() ?? []) if (!map.has(issue.furnitureId)) map.set(issue.furnitureId, ISSUE_TEXT[issue.kind]);
  return map;
});
const issueIds = computed(() => new Set(issues.value.keys()));
function nextIssue() {
  const ids = [...issueIds.value];
  setMode("furniture");
  select({ kind: "furniture", id: ids[(ids.indexOf(selection.value?.id ?? "") + 1) % ids.length] });
}

const item = computed<SelectedItem | null>(() => {
  void revision.value;
  const picked = selection.value;
  if (picked?.kind !== "furniture" || !draft.value) return null;
  const found = draft.value.document.furniture[picked.id];
  if (found) {
    return {
      ...found,
      id: picked.id,
      label: entryLabels.get(`${found.categoryId}|${found.presetId}`) ?? entries.find((entry) => entry.semanticCategory === found.categoryId)?.label ?? "家具",
      elevation: found.elevation ?? (isWallMounted(found) ? defaultElevation(found.categoryId) : 0),
      wallMounted: isWallMounted(found),
      virtual: false,
      issue: issues.value.get(picked.id) ?? "",
    };
  }
  const node = virtualNode.value;
  return node && {
    id: node.id, label: "窗帘", categoryId: node.categoryId, presetId: node.presetId, rotation: node.planRotationDeg ?? 0, elevation: 0,
    width: Math.round(node.width * 1000), depth: Math.round(node.depth * 1000), height: Math.round(node.height * 1000),
    wallMounted: false, virtual: true, issue: "",
  };
});
const inspector = computed(() => ({ draft: draft.value!, revision: revision.value, selection: selection.value, item: item.value, entries, edit }));

const drawerHeight = computed(() => {
  const tall = { catalog: 0.56, replace: 0.56, size: 0.36, name: 0.36, finish: 0.4, wall: 0.38, pen: 0.3 };
  return drawer.value ? Math.round(Math.max(210, screen.height * tall[drawer.value])) : 0;
});
const drawerTitle = computed(() => ({ catalog: "添加家具", pen: "画墙", size: item.value?.label, replace: "更换家具", name: "空间名称", finish: "墙面", wall: "墙体" })[drawer.value ?? "catalog"]);
const dock = computed<{ icon: IconName; label: string; on?: boolean; run: () => void }[]>(() => {
  const toggle = (next: NonNullable<typeof drawer.value>) => () => { drawer.value = drawer.value === next ? null : next; };
  const kind = selection.value?.kind;
  const done = { icon: "check" as const, label: "完成", run: () => select(null) };
  if (kind === "furniture") {
    const swap = { icon: "swap" as const, label: "更换", on: drawer.value === "replace", run: toggle("replace") };
    if (item.value?.virtual) return [done, swap];
    return [
      done,
      ...(item.value?.wallMounted ? [] : [{ icon: "rotate" as const, label: "旋转", run: () => void rotate() }]),
      { icon: "copy", label: "复制", run: duplicate },
      swap,
      { icon: "size", label: "尺寸", on: drawer.value === "size", run: toggle("size") },
      { icon: "trash", label: "删除", run: () => void remove() },
    ];
  }
  if (kind === "wall") return [done, { icon: "size", label: "类型和厚度", on: drawer.value === "wall", run: toggle("wall") }, { icon: "trash", label: "拆除", run: () => void remove() }];
  if (kind === "room") return [done, { icon: "pen", label: "空间名称", on: drawer.value === "name", run: toggle("name") }, { icon: "wall", label: "墙面", on: drawer.value === "finish", run: toggle("finish") }];
  const furniture = { icon: "sofa" as const, label: "家具", on: mode.value === "furniture" && drawer.value === "catalog", run: () => { setMode("furniture"); toggle("catalog")(); } };
  const aiRender = { icon: "spark" as const, label: renderCount.value ? `效果图(${renderCount.value})` : "效果图", on: studioOpen.value, run: openRenderStudio };
  if (view.value === "3d") return [furniture, aiRender];
  return [furniture, { icon: "wall" as const, label: "墙体", on: mode.value === "wall", run: () => { setMode("wall"); toggle("pen")(); } }, aiRender];
});
const insets = computed<Insets>(() => {
  if (phone.value) return { top: 16, right: 14, bottom: Math.max(16, drawerHeight.value + 12), left: 14 };
  return { top: 48, right: screen.width >= 1240 ? 330 : 36, bottom: 48, left: 36 };
});

/* ---------- 保存与离开 ---------- */
const saving = ref(false);
const dirty = computed(() => (void revision.value, Boolean(draft.value) && JSON.stringify(draft.value!.document) !== savedText.value));
const unsaved = computed(() => dirty.value || version.value === null);

async function save(title?: string): Promise<boolean> {
  if (saving.value || !draft.value) return false;
  saving.value = true;
  const document = clone(draft.value.document);
  let missing = false;
  try {
    const next = await withSession(() => savePlan(savedId, document, version.value), title);
    if (next === null) return false;
    version.value = next;
    savedText.value = JSON.stringify(document);
    emit("saved", savedId);
    showToast(issueIds.value.size ? `已保存，${issueIds.value.size} 件家具需要调整` : "已保存", "info", issueIds.value.size ? { label: "查看", run: nextIssue } : undefined);
    return true;
  } catch (error) {
    missing = error instanceof ApiError && error.status === 404;
    if (!missing && !(error instanceof ApiError && error.status === 409)) {
      showToast(errorText(error), "error", { label: "重试", run: () => void save() });
      return false;
    }
  } finally {
    saving.value = false;
  }
  return missing ? resolveMissing() : resolveConflict();
}
/** 换了手机号登录，或方案已在别处删除。 */
async function resolveMissing(): Promise<boolean> {
  const choice = await ask("当前账号中没有这份方案", undefined, [
    { value: "copy", label: "另存为新方案", tone: "primary" },
    { value: "switch", label: "换回原来的手机号" },
  ]);
  if (choice === "copy") {
    savedId = newId();
    version.value = null;
    return save();
  }
  if (choice !== "switch") return false;
  await logout();
  return save("用原来的手机号登录");
}
async function resolveConflict(): Promise<boolean> {
  const choice = await ask("这份方案在别处保存过", undefined, [
    { value: "copy", label: "把我的修改另存为新方案", tone: "primary" },
    { value: "latest", label: "放弃我的修改，载入最新版本" },
  ]);
  if (choice === "copy") {
    savedId = newId();
    version.value = null;
    draft.value!.document.name = `${draft.value!.document.name} 副本`.slice(0, 40);
    revision.value += 1;
    return save();
  }
  if (choice === "latest") {
    try {
      const plan = await withSession(() => getPlan(savedId));
      if (plan) start({ ...plan.document, name: plan.name }, plan.version);
    } catch (error) {
      showToast(errorText(error), "error");
    }
  }
  return false;
}
async function leave(proceed: () => void) {
  const choice = await ask("修改还没有保存", undefined, [{ value: "save", label: "保存并离开", tone: "primary" }, { value: "drop", label: "不保存" }]);
  if (!choice || (choice === "save" && !(await save()))) return;
  setGuard(null);
  proceed();
}

function onKey(event: KeyboardEvent) {
  // 弹窗打开时不响应编辑快捷键。
  if (!draft.value || document.querySelector("[role=dialog]") || (event.target instanceof Element && event.target.closest("input, textarea"))) return;
  const command = event.metaKey || event.ctrlKey;
  if (command && event.key.toLowerCase() === "z") {
    event.preventDefault();
    travel(event.shiftKey ? "redo" : "undo");
  } else if (command && event.key.toLowerCase() === "s") {
    event.preventDefault();
    if (unsaved.value) void save();
  } else if (event.key === "Escape") {
    if (placing.value || drawing.value) stopTools();
    else select(null);
  } else if (event.key === "Delete" || event.key === "Backspace") {
    event.preventDefault();
    void remove();
  }
}
function onUnload(event: BeforeUnloadEvent) {
  if (dirty.value) event.preventDefault();
}
watch(() => selection.value?.kind, (kind) => { if (kind === "wall") mode.value = "wall"; });
onMounted(() => {
  setGuard((proceed) => {
    if (!dirty.value) return true;
    void leave(proceed);
    return false;
  });
  window.addEventListener("keydown", onKey);
  window.addEventListener("beforeunload", onUnload);
  void load();
});
onBeforeUnmount(() => {
  alive = false;
  setGuard(null);
  window.removeEventListener("keydown", onKey);
  window.removeEventListener("beforeunload", onUnload);
});
</script>

<style scoped>
.editor { display: flex; flex: 1; flex-direction: column; min-height: 0; }
.bar { position: relative; display: flex; flex: none; align-items: center; gap: 8px; height: 56px; padding: 0 16px 0 10px; border-bottom: 1px solid var(--line); background: #fff; }
.name { width: 230px; height: 36px; padding: 0 10px; border: 1px solid transparent; border-radius: 8px; background: none; color: var(--ink); font-size: 16px; font-weight: 600; text-overflow: ellipsis; }
.name:hover { border-color: var(--line); }
.name:focus { border-color: var(--accent); outline: none; }
.state { color: var(--muted); font-size: 14px; white-space: nowrap; }
.view { position: absolute; left: 50%; transform: translateX(-50%); }
.view button { width: 62px; padding: 0; }
.right { display: flex; align-items: center; gap: 4px; margin-left: auto; }
.right .btn { margin-left: 8px; }
.right .btn.primary { width: 76px; padding: 0; }
.render-trigger { border-color: var(--accent); background: var(--tint); color: var(--brand-deep); padding: 0 12px; }
.render-trigger:hover { background: #f6e0d2; }
.render-badge { display: inline-grid; place-items: center; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 9px; background: var(--brand); color: #fff; font-size: 11px; font-weight: 650; }
.body { position: relative; display: flex; flex: 1; min-height: 0; }
.left { display: flex; flex: none; flex-direction: column; gap: 14px; width: 296px; padding-top: 14px; border-right: 1px solid var(--line); background: #fff; }
.modes { flex: none; margin: 0 16px; }
.modes button { flex: 1; }
.work { position: relative; flex: 1; overflow: hidden; background: #efe8dc; }
.scene { position: absolute; inset: 0 0 auto; min-height: 0; }
.scene :deep(.scene-3d-hint), .scene.shortened :deep(.scene-3d-camera-bar) { display: none; }
.side { position: absolute; top: 14px; right: 14px; z-index: 4; display: flex; width: 296px; max-height: calc(100% - 28px); border-radius: 14px; background: #fff; box-shadow: 0 12px 34px rgba(96, 62, 34, 0.18); }
.notices { position: absolute; top: 14px; left: 0; right: 0; z-index: 3; display: flex; justify-content: center; pointer-events: none; }
.notice { display: flex; align-items: center; gap: 8px; height: 40px; padding: 0 16px; border-radius: 20px; background: var(--ink); color: #fff; font-size: 14px; box-shadow: 0 8px 22px rgba(44, 38, 32, 0.22); pointer-events: auto; white-space: nowrap; }
.notice button { display: grid; place-items: center; width: 32px; height: 32px; margin-right: -10px; }
.notice.warn { background: #fff; color: var(--danger); font-weight: 550; }
.zoom { position: absolute; bottom: 16px; left: 16px; z-index: 3; display: flex; padding: 4px; border-radius: 11px; background: #fff; box-shadow: 0 4px 16px rgba(96, 62, 34, 0.14); }
.zoom button { display: grid; place-items: center; width: 36px; height: 34px; border-radius: 8px; }
.zoom button:hover { background: var(--paper); }
.failure, .loading { display: grid; flex: 1; place-content: center; justify-items: center; gap: 20px; padding: 24px; background: var(--paper); color: var(--ink); font-size: 17px; text-align: center; }
.failure div { display: flex; gap: 10px; }
.loading svg { width: min(620px, 84vw); height: min(56vh, 480px); }

@media (min-width: 768px) and (max-width: 960px) {
  .left { width: 236px; }
  .name { width: 130px; }
  .state { display: none; }
}
@media (max-width: 767px) {
  .bar { gap: 2px; height: 52px; padding: 0 10px 0 4px; }
  .view { position: static; margin-left: 2px; transform: none; }
  .view button { width: 46px; }
  .icon-btn { width: 40px; height: 40px; }
  .right { gap: 0; }
  .right .btn { width: 64px; margin-left: 4px; }
  .body { flex-direction: column; }
  .dock { position: relative; z-index: 6; display: flex; flex: none; height: calc(60px + env(safe-area-inset-bottom)); padding-bottom: env(safe-area-inset-bottom); border-top: 1px solid var(--line); background: #fff; }
  .dock button { display: grid; flex: 1; place-content: center; justify-items: center; gap: 2px; font-size: 12px; }
  .dock button.on { color: var(--brand); font-weight: 600; }
  .drawer { position: absolute; right: 0; bottom: calc(60px + env(safe-area-inset-bottom)); left: 0; z-index: 5; display: flex; flex-direction: column; gap: 10px; overflow: hidden; border-radius: 18px 18px 0 0; background: #fff; box-shadow: 0 -10px 30px rgba(96, 62, 34, 0.16); }
  .drawer > header { display: flex; flex: none; align-items: center; justify-content: space-between; padding: 8px 8px 0 16px; }
  .drawer h2 { font-size: 17px; }
  .zoom { top: 12px; right: 12px; bottom: auto; left: auto; flex-direction: column; }
  .zoom button:not(:nth-child(2)) { display: none; }
  .zoom button { width: 38px; height: 38px; }
}
</style>
