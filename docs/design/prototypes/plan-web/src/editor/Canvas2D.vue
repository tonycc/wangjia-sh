<template>
  <div ref="host" class="canvas" :class="{ crosshair: placing || pen, grabbing: gesture === 'pan' }">
    <svg
      ref="svg"
      :viewBox="viewBox"
      @pointerdown="down"
      @pointermove="move"
      @pointerup="up"
      @pointercancel="abort"
      @pointerleave="ghost = null"
      @wheel.prevent="wheel"
      @contextmenu.prevent
    >
      <FloorPatterns />
      <g transform="scale(1,-1)">
        <path v-for="room in structure.rooms" :key="room.id" :d="room.path" :fill="floorFill(room)" />
        <path v-if="roomShape" class="room-on" :d="roomShape.path" :stroke-width="px(2.5)" />

        <g :class="{ faded: mode === 'wall' }">
          <g
            v-for="item in furniture"
            :key="item.id"
            :data-hit="mode === 'furniture' && !placing ? `furniture:${item.id}` : undefined"
            class="item"
            :transform="`translate(${item.x} ${item.y}) rotate(${item.rotation})`"
          >
            <rect class="touch" :x="-Math.max(item.width, px(18)) / 2" :y="-Math.max(item.depth, px(18)) / 2" :width="Math.max(item.width, px(18))" :height="Math.max(item.depth, px(18))" />
            <g :transform="`translate(${-item.width / 2} ${-item.depth / 2})`"><Shapes :shapes="item.shapes" :ink="item.ink" /></g>
            <rect v-if="issues.has(item.id)" class="bad" :x="-item.width / 2" :y="-item.depth / 2" :width="item.width" :height="item.depth" :stroke-width="px(2)" />
          </g>
        </g>

        <path
          v-for="wall in structure.walls"
          :key="wall.id"
          :d="wall.path"
          :data-hit="mode === 'wall' && !pen ? `wall:${wall.id}` : undefined"
          class="wall"
          :class="{ on: wall.id === wallShape?.id, virtual: wall.structure === 'virtual', live: mode === 'wall' }"
          :fill="wall.fill"
          :stroke-width="wall.structure === 'virtual' ? px(3) : px(10)"
        />
        <path v-for="pillar in structure.pillars" :key="pillar.id" :d="pillar.path" :fill="pillar.fill" />
        <g class="openings">
          <path v-for="opening in structure.openings" :key="opening.id" :d="opening.clearPath" fill="#fffdf9" />
          <template v-for="opening in structure.openings" :key="`l-${opening.id}`">
            <path :d="opening.lines.join('')" class="glass" />
            <path v-if="opening.arcPath" :d="opening.arcPath" class="arc" />
            <path v-if="opening.leafPath" :d="opening.leafPath" class="leaf" />
          </template>
        </g>

        <template v-for="dim in dimensions" :key="dim.id">
          <text class="dim" :font-size="px(11)" :stroke-width="px(3)" :transform="`translate(${dim.x} ${dim.y}) rotate(${dim.rotation}) scale(1,-1)`">{{ dim.text }}</text>
        </template>

        <g v-if="gesture !== 'drag'" class="labels">
          <g v-for="label in labels" :key="label.id" :transform="`translate(${label.x} ${label.y}) scale(1,-1)`">
            <text :font-size="px(13)" :stroke-width="px(4)" class="name">{{ label.name }}</text>
            <text v-if="label.area" :font-size="px(11)" :stroke-width="px(4)" :y="px(15)" class="area">{{ label.area }}</text>
          </g>
        </g>

        <g v-if="selected && !placing" :transform="`translate(${selected.x} ${selected.y}) rotate(${selected.rotation})`">
          <rect
            v-if="coarse"
            class="touch"
            :data-hit="`furniture:${selected.id}`"
            :x="-Math.max(selected.width, px(44)) / 2"
            :y="-Math.max(selected.depth, px(44)) / 2"
            :width="Math.max(selected.width, px(44))"
            :height="Math.max(selected.depth, px(44))"
          />
          <rect class="frame" :x="-selected.width / 2" :y="-selected.depth / 2" :width="selected.width" :height="selected.depth" :stroke-width="px(2)" />
          <template v-if="!coarse">
            <template v-if="!wallMounted">
              <line class="stem" x1="0" :y1="selected.depth / 2" x2="0" :y2="selected.depth / 2 + px(26)" :stroke-width="px(1.5)" />
              <circle data-hit="rotate" class="knob" cx="0" :cy="selected.depth / 2 + px(26)" :r="px(7)" :stroke-width="px(2)" />
            </template>
          </template>
          <template v-for="handle in handles" :key="handle.key">
            <rect :data-hit="`scale:${handle.key}`" class="touch" :x="handle.x - px(16)" :y="handle.y - px(16)" :width="px(32)" :height="px(32)" />
            <circle :data-hit="`scale:${handle.key}`" class="knob" :cx="handle.x" :cy="handle.y" :r="px(coarse ? 7 : 5)" :stroke-width="px(2)" />
          </template>
        </g>

        <template v-if="wallShape && !wallPreview">
          <template v-for="end in (['a', 'b'] as const)" :key="end">
            <circle :data-hit="`end:${end}`" class="touch" :cx="end === 'a' ? wallShape.ax : wallShape.bx" :cy="end === 'a' ? wallShape.ay : wallShape.by" :r="px(18)" />
            <circle :data-hit="`end:${end}`" class="knob" :cx="end === 'a' ? wallShape.ax : wallShape.bx" :cy="end === 'a' ? wallShape.ay : wallShape.by" :r="px(7)" :stroke-width="px(2)" />
          </template>
        </template>
        <template v-if="wallPreview">
          <line class="wall-new" :x1="wallPreview.a.x" :y1="wallPreview.a.y" :x2="wallPreview.b.x" :y2="wallPreview.b.y" :stroke-width="Math.max(wallPreview.thickness, px(4))" />
          <text class="wall-text" :font-size="px(13)" :stroke-width="px(5)" :transform="`translate(${(wallPreview.a.x + wallPreview.b.x) / 2} ${(wallPreview.a.y + wallPreview.b.y) / 2}) scale(1,-1)`" :y="px(-14)">{{ wallPreview.label }}</text>
        </template>
        <circle v-if="pen && cursor" class="cursor" :class="{ snapped: cursor.kind === 'node' || cursor.kind === 'wall' }" :cx="cursor.point.x" :cy="cursor.point.y" :r="px(6)" :stroke-width="px(2)" />

        <g v-if="placing && ghostPose" class="ghost" :transform="`translate(${ghostPose.x} ${ghostPose.y}) rotate(${ghostPose.rotation})`">
          <rect :class="{ bad: !ghostPose.valid }" :x="-placing.defaultWidth / 2" :y="-placing.defaultDepth / 2" :width="placing.defaultWidth" :height="placing.defaultDepth" :stroke-width="px(2)" />
          <g :transform="`translate(${-placing.defaultWidth / 2} ${-placing.defaultDepth / 2})`"><Shapes :shapes="placing.shapes" :ink="placing.ink" /></g>
        </g>
      </g>
    </svg>
    <span v-if="angle !== null" class="angle" :style="angleStyle">{{ angle }}°</span>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { isWallMounted, type WallSnapResult } from "@tonycc/plan-editor";
import type { FurnitureCatalogEntry } from "@plan-editor-vue/furnitureCatalog";
import { computeDragRotation, normalizeAngle } from "@plan-editor-vue/furnitureRotation";
import { planCanvas } from "@plan-editor-vue/planCanvas";
import { structureCanvas } from "@plan-editor-vue/structureCanvas";
import type { PlanDraft } from "../draft";
import { floorFill } from "../ui/floor";
import FloorPatterns from "../ui/FloorPatterns.vue";
import Shapes from "../ui/Shapes.vue";
import type { Insets, Mode, Selection, WallPen } from "./types";

interface Point { x: number; y: number }

const props = defineProps<{
  draft: PlanDraft;
  revision: number;
  structureRevision: number;
  mode: Mode;
  selection: Selection;
  placing: FurnitureCatalogEntry | null;
  pen: WallPen | null;
  issues: ReadonlySet<string>;
  insets: Insets;
  coarse: boolean;
  /** 右侧属性卡占用的宽度（像素）。 */
  card: number;
}>();
const emit = defineEmits<{
  select: [selection: Selection];
  /** 拖动过程中内容有变化。 */
  change: [];
  /** 一次拖动结束。 */
  settle: [];
  place: [point: Point];
  draw: [a: Point, b: Point];
  moveWall: [id: string, offset: number];
  moveEnd: [id: string, end: "a" | "b", point: Point];
}>();

const TAP_PX = 5;
const host = ref<HTMLElement | null>(null);
const svg = ref<SVGSVGElement | null>(null);
const size = ref({ width: 1, height: 1 });
/** 画布中心的世界坐标，以及每毫米对应的像素。 */
const camera = ref({ x: 0, y: 0, scale: 0.05 });
let framed = true;

const structure = computed(() => {
  void props.structureRevision;
  return structureCanvas(props.draft.document, { includeVirtualWalls: props.mode === "wall" });
});
const furniture = computed(() => {
  void props.revision;
  // 只取家具符号，墙体和房间另行缓存。
  return planCanvas({ ...props.draft.document, nodes: {}, walls: {}, openings: {}, rooms: {}, structuralElements: {} }).furniture;
});

const viewBox = computed(() => {
  const { x, y, scale } = camera.value;
  const width = size.value.width / scale;
  const height = size.value.height / scale;
  return `${x - width / 2} ${-y - height / 2} ${width} ${height}`;
});
const px = (value: number) => value / camera.value.scale;

function fit() {
  const { minX, minY, maxX, maxY } = structure.value.grid;
  const { top, right, bottom, left } = props.insets;
  const margin = 450;
  const width = maxX - minX - margin * 2;
  const height = maxY - minY - margin * 2;
  const scale = Math.max(0.005, Math.min((size.value.width - left - right) / width, (size.value.height - top - bottom) / height));
  camera.value = {
    x: (minX + maxX) / 2 + (right - left) / 2 / scale,
    y: (minY + maxY) / 2 - (bottom - top) / 2 / scale,
    scale,
  };
  framed = true;
}
function zoomAt(factor: number, client?: Point) {
  const rect = svg.value!.getBoundingClientRect();
  const at = client ?? { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
  const before = world(at);
  const scale = Math.max(0.015, Math.min(0.5, camera.value.scale * factor));
  camera.value = { ...camera.value, scale };
  const after = world(at);
  camera.value = { x: camera.value.x + before.x - after.x, y: camera.value.y + before.y - after.y, scale };
  framed = false;
}
defineExpose({ fit, zoom: (factor: number) => zoomAt(factor) });

function world(client: Point): Point {
  const rect = svg.value!.getBoundingClientRect();
  const { x, y, scale } = camera.value;
  return {
    x: x + (client.x - rect.left - rect.width / 2) / scale,
    y: y - (client.y - rect.top - rect.height / 2) / scale,
  };
}

let observer: ResizeObserver | null = null;
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    size.value = { width: Math.max(1, entry.contentRect.width), height: Math.max(1, entry.contentRect.height) };
    if (framed) fit();
  });
  observer.observe(host.value!);
});
onBeforeUnmount(() => observer?.disconnect());
watch(() => props.insets, () => { if (framed) fit(); });

const selected = computed(() => (props.selection?.kind === "furniture" ? furniture.value.find((item) => item.id === props.selection!.id) ?? null : null));
const wallMounted = computed(() => Boolean(selected.value && isWallMounted(selected.value)));
const wallShape = computed(() => (props.selection?.kind === "wall" ? structure.value.walls.find((wall) => wall.id === props.selection!.id) ?? null : null));
const roomShape = computed(() => (props.selection?.kind === "room" ? structure.value.rooms.find((room) => room.id === props.selection!.id) ?? null : null));
const outlines = computed(() => new Map(structure.value.rooms.map((room) => [
  room.id,
  [...room.path.split("Z")[0].matchAll(/(-?[\d.]+(?:e-?\d+)?)[ ,]+(-?[\d.]+(?:e-?\d+)?)/g)].map((pair) => ({ x: Number(pair[1]), y: Number(pair[2]) })),
])));
function contains(outline: Point[], x: number, y: number) {
  return outline.reduce((odd, point, index) => {
    const before = outline[(index || outline.length) - 1];
    return point.y > y !== before.y > y && x < ((before.x - point.x) * (y - point.y)) / (before.y - point.y) + point.x ? !odd : odd;
  }, false);
}
/** 房间名放在离房间中心最近、又不压住家具的位置；找不到就放回中心。 */
const labels = computed(() => {
  const unit = 1 / camera.value.scale;
  const boxes = furniture.value.map((item) => {
    const turn = (item.rotation * Math.PI) / 180;
    const cos = Math.abs(Math.cos(turn));
    const sin = Math.abs(Math.sin(turn));
    return { x: item.x, y: item.y, w: (item.width * cos + item.depth * sin) / 2, h: (item.width * sin + item.depth * cos) / 2 };
  });
  return structure.value.rooms.flatMap((room) => {
    const outline = outlines.value.get(room.id)!;
    const xs = outline.map((point) => point.x);
    const ys = outline.map((point) => point.y);
    const width = (Math.max(...xs) - Math.min(...xs)) * camera.value.scale;
    const height = (Math.max(...ys) - Math.min(...ys)) * camera.value.scale;
    const full = width > 62 && height > 44;
    const area = full ? room.areaText.replace("m²", "㎡") : "";
    const w = (Math.max(room.name.length * 13, area.length * 6.5) / 2 + 3) * unit;
    if (width < room.name.length * 13 + 4 || height < 16) return [];
    const top = 9 * unit;
    const bottom = (full ? 23 : 9) * unit;
    const free = (x: number, y: number) =>
      [[-w, top], [w, top], [-w, -bottom], [w, -bottom]].every(([dx, dy]) => contains(outline, x + dx, y + dy))
      && boxes.every((box) => Math.abs(box.x - x) > box.w + w || Math.abs(box.y - (y + (top - bottom) / 2)) > box.h + (top + bottom) / 2);
    const step = Math.max(150, 8 * unit);
    let best = { x: room.labelX, y: room.labelY };
    if (!free(best.x, best.y)) {
      let nearest = Infinity;
      for (let x = Math.min(...xs); x <= Math.max(...xs); x += step) {
        for (let y = Math.min(...ys); y <= Math.max(...ys); y += step) {
          const distance = Math.hypot(x - room.labelX, y - room.labelY);
          if (distance < nearest && free(x, y)) {
            nearest = distance;
            best = { x, y };
          }
        }
      }
    }
    return [{ id: room.id, name: room.name, area, ...best }];
  });
});

/** 净尺寸写在房间内侧，贴着对应的墙；与房间名或其他尺寸重叠时略去。 */
const dimensions = computed(() => {
  const picked = props.mode === "wall" ? [...outlines.value] : roomShape.value ? [[roomShape.value.id, outlines.value.get(roomShape.value.id)!] as const] : [];
  if (!picked.length) return [];
  const taken = labels.value.map((label) => ({ x: label.x, y: label.y - (label.area ? px(7) : 0), w: px(label.area ? 24 : label.name.length * 7), h: px(label.area ? 17 : 9) }));
  return picked.flatMap(([id, outline]) => outline.flatMap((from, index) => {
    const to = outline[(index + 1) % outline.length];
    const length = Math.hypot(to.x - from.x, to.y - from.y);
    if (length * camera.value.scale < 44) return [];
    const nx = -(to.y - from.y) / length;
    const ny = (to.x - from.x) / length;
    const middle = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 };
    const side = contains(outline, middle.x + nx * 60, middle.y + ny * 60) ? 1 : -1;
    let rotation = (Math.atan2(to.y - from.y, to.x - from.x) * 180) / Math.PI;
    if (rotation > 90.01) rotation -= 180;
    if (rotation <= -89.99) rotation += 180;
    const x = middle.x + nx * side * px(10);
    const y = middle.y + ny * side * px(10);
    const upright = Math.abs(rotation) > 45;
    const box = { x, y, w: px(upright ? 6 : 14), h: px(upright ? 14 : 6) };
    if (taken.some((other) => Math.abs(other.x - x) < other.w + box.w && Math.abs(other.y - y) < other.h + box.h)) return [];
    taken.push(box);
    return [{ id: `${id}-${index}`, x, y, rotation, text: String(Math.round(length)) }];
  }));
});

type HandleKey = "nw" | "ne" | "sw" | "se" | "w" | "e";
const handles = computed(() => {
  const item = selected.value;
  // 家具在屏幕上太小时，手柄会盖住它而无法拖动；放大画布后再显示。
  const shortest = item ? (wallMounted.value ? item.width : Math.min(item.width, item.depth)) * camera.value.scale : 0;
  if (!item || shortest < (props.coarse ? 60 : 20)) return [];
  const x = item.width / 2;
  const y = item.depth / 2;
  const all: { key: HandleKey; x: number; y: number }[] = wallMounted.value
    ? [{ key: "w", x: -x, y: 0 }, { key: "e", x, y: 0 }]
    : [{ key: "nw", x: -x, y: -y }, { key: "ne", x, y: -y }, { key: "sw", x: -x, y }, { key: "se", x, y }];
  return all;
});

const ghost = ref<Point | null>(null);
const ghostPose = computed(() => {
  const entry = props.placing;
  if (!entry || !ghost.value) return null;
  const { kernel } = props.draft;
  const footprint = { width: entry.defaultWidth, depth: entry.defaultDepth };
  if (isWallMounted({ categoryId: entry.semanticCategory })) {
    const spot = kernel.wallMountAt(ghost.value, footprint);
    return spot ? { ...spot, valid: true } : { ...ghost.value, rotation: 0, valid: false };
  }
  const spot = kernel.placeAt(ghost.value, { ...footprint, categoryId: entry.semanticCategory, rotation: 0 });
  return { ...(spot ?? ghost.value), rotation: 0, valid: Boolean(spot) };
});

const cursor = shallowRef<WallSnapResult | null>(null);
const penStart = shallowRef<Point | null>(null);
watch(() => props.pen, () => {
  cursor.value = null;
  penStart.value = null;
});
const wallDrag = shallowRef<{ a: Point; b: Point; thickness: number; label: string } | null>(null);
const wallPreview = computed(() => {
  if (wallDrag.value) return wallDrag.value;
  if (!props.pen || !penStart.value || !cursor.value) return null;
  const a = penStart.value;
  const b = cursor.value.point;
  const length = Math.round(Math.hypot(b.x - a.x, b.y - a.y));
  return length ? { a, b, thickness: props.pen.structure === "virtual" ? 0 : props.pen.thickness, label: `${length} mm` } : null;
});

type Drag =
  | { kind: "pan"; camera: { x: number; y: number; scale: number } }
  | { kind: "furniture"; id: string; dx: number; dy: number }
  | { kind: "scale"; id: string; key: HandleKey; center: Point; width: number; depth: number; from: Point }
  | { kind: "rotate"; id: string; center: Point; rotation: number; from: Point }
  | { kind: "wall"; id: string; a: Point; b: Point; thickness: number; normal: Point; from: Point; offset: number }
  | { kind: "end"; id: string; end: "a" | "b"; fixed: Point; thickness: number; point: Point }
  | { kind: "pen"; first: boolean };
const pointers = new Map<number, Point>();
let drag: Drag | null = null;
let start: Point = { x: 0, y: 0 };
let moved = false;
let hit = "";
let pinch: { distance: number; scale: number; anchor: Point } | null = null;
const gesture = ref<"" | "pan" | "drag">("");
const angle = ref<number | null>(null);
const angleStyle = computed(() => {
  if (!selected.value) return {};
  const { x, y, scale } = camera.value;
  return { left: `${size.value.width / 2 + (selected.value.x - x) * scale}px`, top: `${size.value.height / 2 - (selected.value.y - y) * scale}px` };
});

const midpoint = () => {
  const [a, b] = [...pointers.values()];
  return { distance: Math.hypot(a.x - b.x, a.y - b.y), center: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } };
};

function down(event: PointerEvent) {
  const point = { x: event.clientX, y: event.clientY };
  pointers.set(event.pointerId, point);
  svg.value!.setPointerCapture(event.pointerId);
  if (pointers.size === 2) {
    // 第二指落下是要缩放：放弃进行中的拖动。
    dropDrag();
    const { distance, center } = midpoint();
    pinch = { distance: Math.max(1, distance), scale: camera.value.scale, anchor: world(center) };
    return;
  }
  if (pointers.size > 2) return;
  start = point;
  moved = false;
  hit = (event.target as Element).closest("[data-hit]")?.getAttribute("data-hit") ?? "";
  const at = world(point);
  if (event.button === 0 && props.pen) {
    const first = !penStart.value;
    cursor.value = props.draft.kernel.snapWallPoint(at, penStart.value ?? undefined);
    penStart.value ??= cursor.value.point;
    drag = { kind: "pen", first };
    return;
  }
  drag = (event.button === 0 && !props.placing && grab(at, event.pointerType === "touch")) || { kind: "pan", camera: { ...camera.value } };
}

/** 触屏上只有已选中的对象才能拖动，否则手指按在家具或墙上无法平移画布。 */
function grab(at: Point, touch: boolean): Drag | null {
  const [kind, id] = hit.split(":");
  const { document } = props.draft;
  const target = selected.value;
  if (kind === "scale" && target) {
    return { kind: "scale", id: target.id, key: id as HandleKey, center: { x: target.x, y: target.y }, width: target.width, depth: target.depth, from: at };
  }
  if (kind === "rotate" && target) return { kind: "rotate", id: target.id, center: { x: target.x, y: target.y }, rotation: target.rotation, from: at };
  if (kind === "furniture" && (!touch || target?.id === id)) {
    const item = document.furniture[id];
    return { kind: "furniture", id, dx: at.x - item.x, dy: at.y - item.y };
  }
  const wall = wallShape.value;
  if (kind === "end" && wall) {
    const fixed = id === "a" ? { x: wall.bx, y: wall.by } : { x: wall.ax, y: wall.ay };
    return { kind: "end", id: wall.id, end: id as "a" | "b", fixed, thickness: wall.thickness, point: at };
  }
  if (kind === "wall" && (!touch || wall?.id === id)) {
    const target = structure.value.walls.find((item) => item.id === id)!;
    const length = Math.hypot(target.bx - target.ax, target.by - target.ay) || 1;
    return {
      kind: "wall", id, thickness: target.thickness, from: at, offset: 0,
      a: { x: target.ax, y: target.ay }, b: { x: target.bx, y: target.by },
      normal: { x: -(target.by - target.ay) / length, y: (target.bx - target.ax) / length },
    };
  }
  return null;
}

function move(event: PointerEvent) {
  const point = { x: event.clientX, y: event.clientY };
  const at = world(point);
  if (!pointers.has(event.pointerId)) {
    if (props.placing) ghost.value = at;
    if (props.pen) cursor.value = props.draft.kernel.snapWallPoint(at, penStart.value ?? undefined);
    return;
  }
  pointers.set(event.pointerId, point);
  if (pinch && pointers.size >= 2) {
    const { distance, center } = midpoint();
    const scale = Math.max(0.015, Math.min(0.5, pinch.scale * (distance / pinch.distance)));
    camera.value = { ...camera.value, scale };
    const now = world(center);
    camera.value = { x: camera.value.x + pinch.anchor.x - now.x, y: camera.value.y + pinch.anchor.y - now.y, scale };
    framed = false;
    return;
  }
  if (!drag) return;
  if (!moved) {
    if (Math.hypot(point.x - start.x, point.y - start.y) < TAP_PX) return;
    moved = true;
    if (drag.kind === "furniture" || drag.kind === "wall") emit("select", { kind: drag.kind, id: drag.id });
    if (drag.kind === "furniture" || drag.kind === "scale" || drag.kind === "rotate") props.draft.begin();
    gesture.value = drag.kind === "pan" ? "pan" : "drag";
  }
  const { kernel } = props.draft;
  if (drag.kind === "pan") {
    camera.value = { ...drag.camera, x: drag.camera.x - (point.x - start.x) / drag.camera.scale, y: drag.camera.y + (point.y - start.y) / drag.camera.scale };
    framed = false;
  } else if (drag.kind === "pen") {
    cursor.value = kernel.snapWallPoint(at, penStart.value ?? undefined);
  } else if (drag.kind === "furniture") {
    kernel.move(drag.id, at.x - drag.dx, at.y - drag.dy);
    emit("change");
  } else if (drag.kind === "rotate") {
    const next = computeDragRotation({ startRotation: drag.rotation, center: drag.center, startPoint: drag.from, currentPoint: at, shiftKey: event.shiftKey, altKey: event.altKey });
    kernel.rotate(drag.id, next - props.draft.document.furniture[drag.id].rotation);
    angle.value = normalizeAngle(props.draft.document.furniture[drag.id].rotation);
    emit("change");
  } else if (drag.kind === "scale") {
    scale(drag, at);
    emit("change");
  } else if (drag.kind === "wall") {
    const step = event.altKey ? 10 : 50;
    drag.offset = Math.round(((at.x - drag.from.x) * drag.normal.x + (at.y - drag.from.y) * drag.normal.y) / step) * step;
    const shift = { x: drag.normal.x * drag.offset, y: drag.normal.y * drag.offset };
    wallDrag.value = {
      a: { x: drag.a.x + shift.x, y: drag.a.y + shift.y }, b: { x: drag.b.x + shift.x, y: drag.b.y + shift.y },
      thickness: drag.thickness, label: `${Math.abs(drag.offset)} mm`,
    };
  } else {
    drag.point = kernel.snapWallPoint(at, drag.fixed).point;
    wallDrag.value = { a: drag.fixed, b: drag.point, thickness: drag.thickness, label: `${Math.round(Math.hypot(drag.point.x - drag.fixed.x, drag.point.y - drag.fixed.y))} mm` };
  }
}

function scale(active: Extract<Drag, { kind: "scale" }>, at: Point) {
  const { kernel, document } = props.draft;
  const item = document.furniture[active.id];
  if (isWallMounted(item)) {
    const turn = (item.rotation * Math.PI) / 180;
    const along = (at.x - active.from.x) * Math.cos(turn) + (at.y - active.from.y) * Math.sin(turn);
    const edge = active.key === "e" ? 1 : -1;
    kernel.dragWallEdge(active.id, edge, active.width + edge * along, { ...active.center, width: active.width });
    return;
  }
  const from = Math.max(1, Math.hypot(active.from.x - active.center.x, active.from.y - active.center.y));
  const factor = Math.hypot(at.x - active.center.x, at.y - active.center.y) / from;
  kernel.scaleTo(active.id, active.width * factor, active.depth * factor);
}

function up(event: PointerEvent) {
  pointers.delete(event.pointerId);
  if (pinch) {
    if (pointers.size < 2) pinch = null;
    drag = null;
    return;
  }
  const active = drag;
  drag = null;
  gesture.value = "";
  angle.value = null;
  wallDrag.value = null;
  if (!active) return;
  if (active.kind === "pen") {
    // 按住拖出一段，或先后点两下，都能画一面墙。
    if (!penStart.value || !cursor.value || (active.first && !moved)) return;
    const from = penStart.value;
    penStart.value = null;
    emit("draw", from, cursor.value.point);
    return;
  }
  if (!moved) {
    tap({ x: event.clientX, y: event.clientY });
    return;
  }
  if (active.kind === "wall") {
    if (active.offset) emit("moveWall", active.id, active.offset);
  } else if (active.kind === "end") emit("moveEnd", active.id, active.end, active.point);
  else if (active.kind !== "pan") emit("settle");
}

function tap(client: Point) {
  const at = world(client);
  if (props.placing) {
    emit("place", at);
    return;
  }
  const [kind, id] = hit.split(":");
  if (kind === "furniture" || kind === "wall") {
    emit("select", { kind, id });
    uncover(at);
    return;
  }
  if (kind) return;
  const wall = props.mode === "wall" ? props.draft.kernel.wallAt(at, px(12)) : null;
  const room = props.draft.kernel.roomAt(at);
  emit("select", wall ? { kind: "wall", id: wall } : room ? { kind: "room", id: room } : null);
  if (wall || room) uncover(at);
}
/** 刚点选的位置会被右侧属性卡挡住时，把画面左移。 */
function uncover(at: Point) {
  const hidden = (at.x - camera.value.x) * camera.value.scale + size.value.width / 2 - (size.value.width - props.card - 40);
  if (props.card && hidden > 0) camera.value = { ...camera.value, x: camera.value.x + hidden / camera.value.scale };
}

function dropDrag() {
  if (drag && moved && (drag.kind === "furniture" || drag.kind === "scale" || drag.kind === "rotate")) {
    props.draft.cancel();
    emit("change");
  }
  if (drag?.kind === "pen" && drag.first) penStart.value = null;
  drag = null;
  gesture.value = "";
  angle.value = null;
  wallDrag.value = null;
}
function abort(event: PointerEvent) {
  pointers.delete(event.pointerId);
  pinch = null;
  dropDrag();
}
function wheel(event: WheelEvent) {
  zoomAt(Math.exp(-Math.max(-60, Math.min(60, event.deltaY)) * (event.ctrlKey ? 0.012 : 0.004)), { x: event.clientX, y: event.clientY });
}
</script>

<style scoped>
.canvas { position: absolute; inset: 0; overflow: hidden; }
svg { width: 100%; height: 100%; touch-action: none; user-select: none; -webkit-user-select: none; cursor: default; }
.crosshair svg { cursor: crosshair; }
.grabbing svg { cursor: grabbing; }
.item { cursor: move; }
.crosshair .item { cursor: inherit; }
.touch { fill: transparent; }
.faded { opacity: 0.32; pointer-events: none; }
.wall { stroke: transparent; pointer-events: none; }
.wall.live { cursor: pointer; pointer-events: all; }
.wall.virtual { stroke: #b0a493; stroke-dasharray: 90 70; }
.wall.live:hover { fill: #7d5a48; }
.wall.on, .wall.on:hover { fill: var(--accent); }
.wall.virtual.on { stroke: var(--accent); }
.crosshair .wall { pointer-events: none; }
.openings { pointer-events: none; }
.glass { fill: none; stroke: #6f6a61; stroke-width: 20; }
.arc { fill: none; stroke: #b9ae9e; stroke-width: 12; }
.leaf { fill: none; stroke: #6f6a61; stroke-width: 28; }
.room-on { fill: rgba(208, 110, 68, 0.1); stroke: var(--accent); }
text { text-anchor: middle; dominant-baseline: middle; pointer-events: none; }
.dim { fill: #7b6f60; }
.labels { pointer-events: none; }
.name, .area, .dim, .wall-text { paint-order: stroke; stroke: rgba(255, 253, 249, 0.86); stroke-linejoin: round; }
.name { fill: var(--ink); font-weight: 600; }
.area { fill: #7b6f60; }
.frame { fill: none; stroke: var(--accent); pointer-events: none; }
.stem { stroke: var(--accent); }
.knob { fill: #fff; stroke: var(--accent); cursor: pointer; }
.bad { fill: rgba(178, 52, 52, 0.14); stroke: var(--danger); pointer-events: none; }
.wall-new { stroke: var(--accent); stroke-linecap: square; opacity: 0.75; pointer-events: none; }
.wall-text { fill: var(--brand-deep); font-weight: 650; }
.cursor { fill: #fff; stroke: var(--accent); pointer-events: none; }
.cursor.snapped { fill: var(--accent); }
.ghost { opacity: 0.85; pointer-events: none; }
.ghost > rect { fill: rgba(208, 110, 68, 0.16); stroke: var(--accent); }
.ghost > rect.bad { fill: rgba(178, 52, 52, 0.16); stroke: var(--danger); }
.angle { position: absolute; padding: 3px 10px; border-radius: 8px; background: var(--ink); color: #fff; font-size: 13px; transform: translate(-50%, -50%); pointer-events: none; }
</style>
