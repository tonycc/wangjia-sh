<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />
    <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

    <div class="content-panel plan-editor" v-loading="loading" element-loading-text="正在生成布局…">
      <template v-if="draft && canvas">
        <div class="panel-toolbar">
          <div>
            <h2 class="page-title">{{ planName }}</h2>
            <p class="page-subtitle">{{ dispositionText }}</p>
          </div>
          <el-button type="primary" size="small" :loading="saving" :disabled="loading" @click="save">保存布局</el-button>
        </div>
        <div class="plan-stage">
          <div class="canvas-shell">
            <svg
              class="plan-canvas"
              :viewBox="canvas.viewBox"
              @pointermove="moveDrag"
              @pointerup="endDrag"
              @pointercancel="endDrag"
            >
              <defs>
                <pattern
                  id="layout-wood-grain"
                  patternUnits="userSpaceOnUse"
                  width="280"
                  height="90"
                  patternTransform="rotate(-6)"
                >
                  <rect width="280" height="90" fill="#f3e8d8" />
                  <path
                    d="M0 14 H280 M0 32 H280 M0 50 H280 M0 68 H280 M0 86 H280"
                    stroke="#e2d0b4"
                    stroke-width="4"
                    fill="none"
                  />
                </pattern>
                <pattern id="layout-tile-floor" patternUnits="userSpaceOnUse" width="220" height="220">
                  <rect width="220" height="220" fill="#f7f8f8" />
                  <path
                    d="M0 0 H220 M0 110 H220 M0 220 H220 M0 0 V220 M110 0 V220 M220 0 V220"
                    stroke="#e6e8e7"
                    stroke-width="6"
                    fill="none"
                  />
                </pattern>
              </defs>
              <g ref="canvasGroup" transform="scale(1,-1)">
                <rect
                  class="canvas-backdrop"
                  :x="canvas.grid.minX"
                  :y="canvas.grid.minY"
                  :width="canvas.grid.maxX - canvas.grid.minX"
                  :height="canvas.grid.maxY - canvas.grid.minY"
                  @pointerdown="clearSelection"
                />
                <line
                  v-for="(line, index) in gridLines.vertical"
                  :key="`gv-${index}`"
                  class="grid-line"
                  :x1="line.x1"
                  :y1="line.y1"
                  :x2="line.x2"
                  :y2="line.y2"
                />
                <line
                  v-for="(line, index) in gridLines.horizontal"
                  :key="`gh-${index}`"
                  class="grid-line"
                  :x1="line.x1"
                  :y1="line.y1"
                  :x2="line.x2"
                  :y2="line.y2"
                />

                <path
                  v-for="room in canvas.rooms"
                  :key="`floor-${room.id}`"
                  class="room-floor"
                  :d="room.path"
                  :fill="roomFill(room)"
                />
                <path
                  v-for="wall in canvas.walls"
                  :key="`wall-${wall.id}`"
                  class="wall-fill"
                  :d="wall.path"
                  :fill="wall.fill"
                />
                <path
                  v-for="pillar in canvas.pillars"
                  :key="`pillar-${pillar.id}`"
                  class="wall-fill"
                  :d="pillar.path"
                  :fill="pillar.fill"
                />
                <path
                  v-for="opening in canvas.openings"
                  :key="`clear-${opening.id}`"
                  class="opening-clear"
                  :d="opening.clearPath"
                />
                <path
                  v-for="opening in canvas.openings"
                  :key="`lines-${opening.id}`"
                  class="opening-line"
                  :d="opening.lines.join('')"
                  fill="none"
                />
                <path
                  v-for="opening in canvas.openings.filter((item) => item.arcPath)"
                  :key="`arc-${opening.id}`"
                  class="door-arc"
                  :d="opening.arcPath"
                  fill="none"
                />
                <path
                  v-for="opening in canvas.openings.filter((item) => item.leafPath)"
                  :key="`leaf-${opening.id}`"
                  class="door-leaf"
                  :d="opening.leafPath"
                  fill="none"
                />
                <path
                  v-for="dim in canvas.dimensions"
                  :key="`dim-line-${dim.id}`"
                  class="dim-line"
                  :d="dim.linePath"
                  fill="none"
                />
                <g
                  v-for="dim in canvas.dimensions"
                  :key="dim.id"
                  :transform="`translate(${dim.x} ${dim.y}) rotate(${dim.rotation}) scale(1,-1)`"
                >
                  <text class="dim-text" text-anchor="middle" dominant-baseline="middle">{{ dim.text }}</text>
                </g>
                <g
                  v-for="room in canvas.rooms"
                  :key="`label-${room.id}`"
                  class="room-label"
                  :transform="`translate(${room.labelX} ${room.labelY}) scale(1,-1)`"
                >
                  <text class="room-name" text-anchor="middle" dominant-baseline="auto" y="-20">{{ room.name }}</text>
                  <text class="room-area" text-anchor="middle" dominant-baseline="hanging" y="24">{{ room.areaText }}</text>
                </g>

                <g
                  v-for="item in canvas.furniture"
                  :key="item.id"
                  class="plan-furniture"
                  :class="{ selected: item.id === selectedId }"
                  :transform="`translate(${item.x} ${item.y}) rotate(${item.rotation})`"
                  @pointerdown.stop.prevent="startMove($event, item.id)"
                >
                  <rect
                    class="plan-furniture-hit"
                    :class="{ selected: item.id === selectedId }"
                    :x="-item.width / 2"
                    :y="-item.depth / 2"
                    :width="item.width"
                    :height="item.depth"
                  />
                  <g class="plan-furniture-symbol" :transform="`translate(${-item.width / 2} ${-item.depth / 2})`">
                    <template v-for="shape in item.shapes" :key="shape.key">
                      <rect
                        v-if="shape.kind === 'rect'"
                        :x="shape.x"
                        :y="shape.y"
                        :width="shape.width"
                        :height="shape.height"
                        :rx="shape.rx"
                        :ry="shape.rx"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <line
                        v-else-if="shape.kind === 'line'"
                        :x1="shape.x1"
                        :y1="shape.y1"
                        :x2="shape.x2"
                        :y2="shape.y2"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <circle
                        v-else-if="shape.kind === 'circle'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :r="shape.r"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <ellipse
                        v-else-if="shape.kind === 'ellipse'"
                        :cx="shape.cx"
                        :cy="shape.cy"
                        :rx="shape.rx"
                        :ry="shape.ry"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polygon
                        v-else-if="shape.kind === 'polyline' && shape.closed"
                        :points="shape.points"
                        :fill="shape.fill"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                      <polyline
                        v-else-if="shape.kind === 'polyline'"
                        :points="shape.points"
                        fill="none"
                        :stroke="item.ink"
                        :stroke-width="shape.strokeWidth"
                      />
                    </template>
                  </g>
                  <g v-if="item.id === selectedId" class="scale-handles">
                    <rect
                      v-for="handle in scaleHandles(item)"
                      :key="handle.key"
                      class="scale-handle"
                      :x="handle.x"
                      :y="handle.y"
                      :width="handle.size"
                      :height="handle.size"
                      @pointerdown.stop.prevent="startScale($event, item.id)"
                    />
                  </g>
                </g>
              </g>
            </svg>
          </div>
          <aside class="plan-actions">
            <template v-if="selected">
              <div class="action-header">
                <p class="selected-name">{{ labelOf(selected.categoryId) }}</p>
                <p class="selected-size">{{ selected.width }} × {{ selected.depth }} mm</p>
              </div>
              <p class="action-hint">按钮与拖角点均为等比例自由缩放（约 ±10%）。</p>
              <div class="action-buttons">
                <el-button size="small" :disabled="!canShrink" @click="scaleSelected(1 / 1.1)">缩小</el-button>
                <el-button size="small" :disabled="!canGrow" @click="scaleSelected(1.1)">放大</el-button>
                <el-button size="small" @click="rotateSelected">旋转 90°</el-button>
                <el-button size="small" type="danger" plain @click="removeSelected">删除</el-button>
              </div>
            </template>
            <p v-else class="selected-label">点选一件家具后，可放大、缩小、旋转或删除；点击空白处取消选择。</p>
          </aside>
        </div>
      </template>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import type { LayoutDraft } from "@tonycc/plan-editor";
import { ApiClientError, getErrorMessage } from "../api/client";
import { createDraftFromSession, preparePlanSession, saveLayout } from "./client";
import { clearPlanSession, putPlanSession, readPlanSession, writePlanSession } from "./handoff";
import { planCanvas } from "./planCanvas";
import type { StructureRoomFill } from "./structureCanvas";

const route = useRoute();
const router = useRouter();
const loading = ref(true);
const saving = ref(false);
const errorMessage = ref("");
const notice = ref("");
const draft = ref<LayoutDraft | null>(null);
const planName = ref("");
const revision = ref(0);
const selectedId = ref<string | null>(null);
const canvasGroup = ref<SVGGElement | null>(null);
const handoffKey = ref("");

type MoveDrag = { kind: "move"; id: string; dx: number; dy: number };
type ScaleDrag = {
  kind: "scale";
  id: string;
  startWidth: number;
  startDepth: number;
  startDist: number;
};
let drag: MoveDrag | ScaleDrag | null = null;

const canvas = computed(() => {
  revision.value;
  return draft.value ? planCanvas(draft.value.document) : null;
});

const gridLines = computed(() => {
  const model = canvas.value;
  if (!model) {
    return {
      vertical: [] as { x1: number; y1: number; x2: number; y2: number }[],
      horizontal: [] as { x1: number; y1: number; x2: number; y2: number }[],
    };
  }
  const { minX, minY, maxX, maxY, step } = model.grid;
  const vertical = [];
  const horizontal = [];
  const startX = Math.floor(minX / step) * step;
  const startY = Math.floor(minY / step) * step;
  for (let x = startX; x <= maxX + step; x += step) {
    vertical.push({ x1: x, y1: minY, x2: x, y2: maxY });
  }
  for (let y = startY; y <= maxY + step; y += step) {
    horizontal.push({ x1: minX, y1: y, x2: maxX, y2: y });
  }
  return { vertical, horizontal };
});

function roomFill(room: StructureRoomFill): string {
  if (room.wood) return "url(#layout-wood-grain)";
  if (room.tile) return "url(#layout-tile-floor)";
  return room.fill;
}

const selected = computed(() => {
  revision.value;
  if (!draft.value || !selectedId.value) return null;
  return draft.value.document.furniture[selectedId.value] ?? null;
});

const MIN_SIDE = 200;
const MAX_SIDE = 8000;

const canShrink = computed(() => {
  if (!selected.value) return false;
  return Math.min(selected.value.width, selected.value.depth) > MIN_SIDE;
});

const canGrow = computed(() => {
  if (!selected.value) return false;
  return Math.max(selected.value.width, selected.value.depth) < MAX_SIDE;
});

const dispositionText = computed(() => {
  switch (draft.value?.seedDisposition) {
    case "applied":
      return "已载入运营保存的整套家具布局。保存后小程序将看到与当前画布一致的布局。";
    case "stale":
      return "已保存的布局与当前家具目录不一致，画布已改用自动布局。再次保存会覆盖为整套新布局。";
    case "unplaced":
      return "已保存的家具没有落在任何房间里，画布已改用自动布局。保存将写入当前整套布局。";
    default:
      return "还没有运营布局。当前为自动生成结果，保存后将整套房型布局固定给小程序使用。";
  }
});

const labels = computed(() => {
  const map = new Map<string, string>();
  for (const category of draft.value?.categories() ?? []) map.set(category.id, category.label);
  return map;
});

function labelOf(categoryId: string): string {
  return labels.value.get(categoryId) ?? categoryId;
}

async function bootstrap() {
  loading.value = true;
  errorMessage.value = "";
  const key = typeof route.query.handoff === "string" ? route.query.handoff : "";
  handoffKey.value = key;
  let session = readPlanSession(key);
  try {
    if (!session) {
      const planRaw = typeof route.query.plan === "string" ? route.query.plan : "";
      if (!planRaw) throw new Error("缺少户型会话，请从列表重新打开。");
      session = await preparePlanSession(JSON.parse(decodeURIComponent(planRaw)));
      handoffKey.value = putPlanSession(session);
      await router.replace({
        path: "/supply/admin/plan-layouts/edit",
        query: { handoff: handoffKey.value },
      });
    }
    draft.value = createDraftFromSession(session);
    planName.value = `${session.plan.community_name} ${session.plan.name}`.trim();
    revision.value += 1;
  } catch (error) {
    draft.value = null;
    errorMessage.value = getErrorMessage(error, "打开布局失败");
    clearPlanSession(key);
  } finally {
    loading.value = false;
  }
}

async function save() {
  const current = draft.value;
  if (!current) return;
  saving.value = true;
  errorMessage.value = "";
  notice.value = "";
  try {
    await saveLayout(current);
    revision.value += 1;
    notice.value = current.version === null ? "已清除运营布局。" : "布局已保存。";
    const session = readPlanSession(handoffKey.value);
    if (session) {
      session.version = current.version;
      session.seed = current.seed();
      writePlanSession(handoffKey.value, session);
    }
  } catch (error) {
    if (error instanceof ApiClientError && error.statusCode === 409) {
      errorMessage.value = "这份布局刚被别人保存，请关闭后从列表重新打开。";
      return;
    }
    errorMessage.value = getErrorMessage(error, "保存布局失败");
  } finally {
    saving.value = false;
  }
}

function worldPoint(event: PointerEvent): { x: number; y: number } | null {
  const matrix = canvasGroup.value?.getScreenCTM();
  if (!matrix) return null;
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
  return { x: point.x, y: point.y };
}

function scaleHandles(item: { width: number; depth: number }) {
  const size = Math.max(90, Math.min(160, Math.min(item.width, item.depth) * 0.12));
  const hx = item.width / 2;
  const hy = item.depth / 2;
  const half = size / 2;
  return [
    { key: "nw", x: -hx - half, y: -hy - half, size },
    { key: "ne", x: hx - half, y: -hy - half, size },
    { key: "sw", x: -hx - half, y: hy - half, size },
    { key: "se", x: hx - half, y: hy - half, size },
  ];
}

function startMove(event: PointerEvent, id: string) {
  const item = draft.value?.document.furniture[id];
  const point = worldPoint(event);
  if (!item || !point) return;
  selectedId.value = id;
  drag = { kind: "move", id, dx: point.x - item.x, dy: point.y - item.y };
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function startScale(event: PointerEvent, id: string) {
  const item = draft.value?.document.furniture[id];
  const point = worldPoint(event);
  if (!item || !point) return;
  selectedId.value = id;
  const startDist = Math.hypot(point.x - item.x, point.y - item.y);
  if (startDist < 1) return;
  drag = {
    kind: "scale",
    id,
    startWidth: item.width,
    startDepth: item.depth,
    startDist,
  };
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function moveDrag(event: PointerEvent) {
  if (!drag || !draft.value) return;
  const point = worldPoint(event);
  if (!point) return;
  if (drag.kind === "move") {
    draft.value.move(drag.id, point.x - drag.dx, point.y - drag.dy);
  } else {
    const item = draft.value.document.furniture[drag.id];
    if (!item) return;
    const dist = Math.hypot(point.x - item.x, point.y - item.y);
    const factor = dist / drag.startDist;
    draft.value.scaleTo(drag.id, drag.startWidth * factor, drag.startDepth * factor);
  }
  revision.value += 1;
}

function endDrag() {
  drag = null;
}

function clearSelection() {
  if (drag) return;
  selectedId.value = null;
}

function scaleSelected(factor: number) {
  if (!draft.value || !selectedId.value || !selected.value) return;
  draft.value.scaleTo(
    selectedId.value,
    selected.value.width * factor,
    selected.value.depth * factor,
  );
  revision.value += 1;
}

function rotateSelected() {
  if (!draft.value || !selectedId.value) return;
  draft.value.rotate(selectedId.value, 90);
  revision.value += 1;
}

function removeSelected() {
  if (!draft.value || !selectedId.value) return;
  draft.value.remove(selectedId.value);
  if (!draft.value.document.furniture[selectedId.value]) selectedId.value = null;
  revision.value += 1;
}

onMounted(() => {
  void bootstrap();
});
</script>

<style scoped>
.plan-editor {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-height: 420px;
}

.plan-stage {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 240px;
  gap: 16px;
  align-items: start;
}

.canvas-shell {
  border: 1px solid #d9d9d6;
  border-radius: var(--radius-card);
  overflow: hidden;
  background: #e8e8e6;
}

.plan-canvas {
  display: block;
  width: 100%;
  height: min(78vh, 820px);
  touch-action: none;
  cursor: default;
}

.canvas-backdrop {
  fill: transparent;
  cursor: default;
  pointer-events: all;
}

.grid-line {
  stroke: #d4d4d1;
  stroke-width: 10;
  pointer-events: none;
}

.room-floor {
  stroke: none;
  pointer-events: none;
}

.wall-fill {
  stroke: none;
  pointer-events: none;
}

.opening-clear {
  fill: #f6f1e8;
  stroke: none;
  pointer-events: none;
}

.opening-line {
  stroke: #6d736d;
  stroke-width: 26;
  stroke-linecap: square;
  pointer-events: none;
}

.door-arc,
.door-leaf {
  stroke: #8a9089;
  stroke-width: 32;
  stroke-linecap: round;
  stroke-linejoin: round;
  pointer-events: none;
}

.dim-line {
  stroke: #a08b74;
  stroke-width: 14;
  stroke-linecap: square;
  pointer-events: none;
}

.dim-text {
  fill: #8f7a64;
  font-size: 118px;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}

.room-label {
  pointer-events: none;
}

.room-name {
  fill: #222826;
  font-size: 230px;
  font-weight: 600;
  paint-order: stroke;
  stroke: rgba(255, 252, 248, 0.9);
  stroke-width: 48px;
}

.room-area {
  fill: #555c57;
  font-size: 168px;
  paint-order: stroke;
  stroke: rgba(255, 252, 248, 0.9);
  stroke-width: 36px;
}

.plan-furniture {
  cursor: grab;
}

.plan-furniture-hit {
  fill: transparent;
  stroke: none;
}

.plan-furniture-hit.selected {
  fill: rgba(246, 226, 184, 0.45);
  stroke: #8a5a12;
  stroke-width: 40;
}

.plan-furniture-symbol {
  stroke-linecap: round;
  stroke-linejoin: round;
  pointer-events: none;
}

.scale-handles {
  pointer-events: auto;
}

.scale-handle {
  fill: #fff;
  stroke: #8a5a12;
  stroke-width: 24;
  cursor: nwse-resize;
  pointer-events: all;
}

.plan-actions {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-bg-surface, #fff);
}

.action-header {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.selected-name {
  margin: 0;
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
  font-weight: 600;
}

.selected-size {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.action-hint {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 12px;
  line-height: 1.4;
}

.action-buttons {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.action-buttons :deep(.el-button) {
  display: flex;
  width: 100%;
  margin-left: 0;
  margin-right: 0;
  justify-content: center;
}

.selected-label {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-body);
  line-height: 1.5;
}

@media (max-width: 900px) {
  .plan-stage {
    grid-template-columns: 1fr;
  }

  .plan-canvas {
    height: 520px;
  }
}
</style>
