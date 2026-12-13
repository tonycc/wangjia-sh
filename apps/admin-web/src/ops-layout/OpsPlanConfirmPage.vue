<template>
  <section class="ops-page plan-confirm-page">
    <div v-if="errorMessage" class="confirm-alerts">
      <el-alert :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />
    </div>

    <div class="confirm-panel" v-loading="loading" element-loading-text="正在读取户型结构…">
      <div class="confirm-toolbar">
        <div class="confirm-heading">
          <h2 class="confirm-title">{{ title }}</h2>
        </div>
        <el-button type="primary" size="small" :disabled="!session || loading" @click="goNext">下一步：布局</el-button>
      </div>

      <div v-if="session && canvas" class="canvas-shell">
        <svg
          ref="canvasSvg"
          class="plan-canvas"
          :class="{
            panning: spacePressed || viewport.isPanning.value,
            grabbing: viewport.isPanning.value,
          }"
          :viewBox="viewport.viewBox.value"
          @wheel.prevent="onCanvasWheel"
          @pointerdown="onCanvasPointerDown"
          @pointermove="onCanvasPointerMove"
          @pointerup="endPan"
          @pointercancel="endPan"
        >
          <defs>
            <pattern
              id="wood-grain"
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
            <pattern id="tile-floor" patternUnits="userSpaceOnUse" width="220" height="220">
              <rect width="220" height="220" fill="#f7f8f8" />
              <path d="M0 0 H220 M0 110 H220 M0 220 H220 M0 0 V220 M110 0 V220 M220 0 V220" stroke="#e6e8e7" stroke-width="6" fill="none" />
            </pattern>
          </defs>
          <g transform="scale(1,-1)">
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
              :class="{ selected: room.id === selectedRoomId }"
              :d="room.path"
              :fill="roomFill(room)"
              @click="openRoomEditor(room.id)"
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
              @click="openRoomEditor(room.id)"
            >
              <text class="room-name" text-anchor="middle" dominant-baseline="auto" y="-20">{{ room.name }}</text>
              <text class="room-area" text-anchor="middle" dominant-baseline="hanging" y="24">{{ room.areaText }}</text>
            </g>
          </g>
        </svg>

        <div class="zoom-controls" data-testid="canvas-zoom-controls">
          <button
            type="button"
            class="zoom-btn"
            data-testid="zoom-out-btn"
            :disabled="!viewport.canZoomOut.value"
            title="缩小 (-)"
            @click="viewport.zoomOut()"
          >
            −
          </button>
          <button
            type="button"
            class="zoom-btn zoom-percent"
            data-testid="zoom-reset-btn"
            title="重置为 100% (0)"
            @click="viewport.resetView()"
          >
            {{ viewport.zoomPercent.value }}%
          </button>
          <button
            type="button"
            class="zoom-btn"
            data-testid="zoom-in-btn"
            :disabled="!viewport.canZoomIn.value"
            title="放大 (+)"
            @click="viewport.zoomIn()"
          >
            +
          </button>
        </div>
      </div>
    </div>

    <el-dialog
      v-model="editorVisible"
      title="修改空间名称"
      width="420px"
      destroy-on-close
      @closed="selectedRoomId = null"
    >
      <el-form label-position="top" @submit.prevent="confirmRoomEdit">
        <el-form-item label="空间名称">
          <el-select v-model="editingName" placeholder="请选择空间名称" style="width: 100%">
            <el-option
              v-for="item in roomNameOptions"
              :key="item.label"
              :label="item.label"
              :value="item.label"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="editorVisible = false">取消</el-button>
        <el-button type="primary" size="small" :disabled="!editingName" @click="confirmRoomEdit">确定</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, toRaw } from "vue";
import { useRoute, useRouter } from "vue-router";
import { getErrorMessage } from "../api/client";
import { preparePlanSession } from "./client";
import {
  clearPlanSession,
  putPlanSession,
  readPlanSession,
  writePlanSession,
  type PlanSessionPayload,
} from "./handoff";
import { structureCanvas, type StructureRoomFill } from "./structureCanvas";
import { buildRoomNameOptions, resolveRoomTypeForName } from "./roomOptions";
import { useCanvasViewport } from "./useCanvasViewport";

const route = useRoute();
const router = useRouter();
const loading = ref(true);
const errorMessage = ref("");
const session = ref<PlanSessionPayload | null>(null);
const handoffKey = ref("");
const editorVisible = ref(false);
const selectedRoomId = ref<string | null>(null);
const editingName = ref("");
const canvasSvg = ref<SVGSVGElement | null>(null);
const spacePressed = ref(false);
let suppressNextRoomClick = false;

const roomNameOptions = computed(() => {
  const type = selectedRoomId.value
    ? session.value?.roomEdits[selectedRoomId.value]?.type ?? "unknown"
    : "unknown";
  return buildRoomNameOptions(editingName.value, type);
});

const title = computed(() => {
  const plan = session.value?.plan;
  if (!plan) return "确认户型";
  return `${plan.community_name} ${plan.name}`.trim();
});

const canvas = computed(() => {
  const current = session.value;
  if (!current) return null;
  const document = toRaw(current.document);
  const rooms = { ...document.rooms };
  for (const [id, edit] of Object.entries(current.roomEdits)) {
    const room = rooms[id];
    if (!room) continue;
    rooms[id] = { ...toRaw(room), name: edit.name, type: edit.type };
  }
  return structureCanvas({ ...document, rooms });
});

const baseViewBox = computed(() => canvas.value?.viewBox ?? null);
const viewport = useCanvasViewport(baseViewBox);

function onCanvasWheel(event: WheelEvent) {
  viewport.handleWheel(event, canvasSvg.value);
}

function onCanvasPointerDown(event: PointerEvent) {
  if (event.button === 1 || (event.button === 0 && spacePressed.value)) {
    event.preventDefault();
    viewport.startPan(event, canvasSvg.value);
    (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
    return;
  }
  if (event.button === 0) {
    viewport.beginPan(event, canvasSvg.value, { thresholdPx: 4 });
  }
}

function onCanvasPointerMove(event: PointerEvent) {
  if (viewport.hasPanSession()) {
    viewport.movePan(event);
  }
}

function endPan() {
  if (viewport.hasPanSession()) {
    if (viewport.endPan()) {
      suppressNextRoomClick = true;
      queueMicrotask(() => {
        suppressNextRoomClick = false;
      });
    }
  }
}

function onWindowKeyDown(event: KeyboardEvent) {
  const isTyping =
    event.target instanceof HTMLInputElement
    || event.target instanceof HTMLTextAreaElement
    || (event.target instanceof HTMLElement && event.target.isContentEditable);
  if (isTyping || editorVisible.value) return;
  if (event.code === "Space") {
    event.preventDefault();
    spacePressed.value = true;
  } else if (event.key === "+" || event.key === "=") {
    event.preventDefault();
    viewport.zoomIn();
  } else if (event.key === "-" || event.key === "_") {
    event.preventDefault();
    viewport.zoomOut();
  } else if (event.key === "0") {
    event.preventDefault();
    viewport.resetView();
  }
}

function onWindowKeyUp(event: KeyboardEvent) {
  if (event.code === "Space") {
    spacePressed.value = false;
  }
}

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
  if (room.wood) return "url(#wood-grain)";
  if (room.tile) return "url(#tile-floor)";
  return room.fill;
}

function openRoomEditor(roomId: string) {
  if (suppressNextRoomClick) {
    suppressNextRoomClick = false;
    return;
  }
  const current = session.value;
  if (!current?.roomEdits[roomId]) return;
  selectedRoomId.value = roomId;
  editingName.value = current.roomEdits[roomId].name;
  editorVisible.value = true;
}

function confirmRoomEdit() {
  const current = session.value;
  const roomId = selectedRoomId.value;
  if (!current || !roomId || !current.roomEdits[roomId]) return;
  const name = editingName.value.trim();
  if (!name) return;
  current.roomEdits[roomId].name = name;
  current.roomEdits[roomId].type = resolveRoomTypeForName(name, current.roomEdits[roomId].type);
  if (handoffKey.value) writePlanSession(handoffKey.value, current);
  editorVisible.value = false;
}

async function bootstrap() {
  loading.value = true;
  errorMessage.value = "";
  const key = typeof route.query.handoff === "string" ? route.query.handoff : "";
  handoffKey.value = key;
  const existing = readPlanSession(key);
  if (existing?.document) {
    session.value = existing;
    loading.value = false;
    return;
  }
  const planRaw = typeof route.query.plan === "string" ? route.query.plan : "";
  if (!planRaw) {
    errorMessage.value = "缺少户型信息，请从户型布局列表重新打开。";
    loading.value = false;
    return;
  }
  try {
    const plan = JSON.parse(decodeURIComponent(planRaw));
    const prepared = await preparePlanSession(plan);
    const nextKey = key || putPlanSession(prepared);
    handoffKey.value = nextKey;
    writePlanSession(nextKey, prepared);
    session.value = prepared;
    if (!key) {
      await router.replace({
        path: "/supply/admin/plan-layouts/confirm",
        query: { handoff: nextKey },
      });
    }
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "打开户型失败");
    clearPlanSession(key);
  } finally {
    loading.value = false;
  }
}

function goNext() {
  if (!session.value || !handoffKey.value) return;
  writePlanSession(handoffKey.value, session.value);
  void router.push({
    path: "/supply/admin/plan-layouts/edit",
    query: { handoff: handoffKey.value },
  });
}

onMounted(() => {
  window.addEventListener("keydown", onWindowKeyDown);
  window.addEventListener("keyup", onWindowKeyUp);
  void bootstrap();
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onWindowKeyDown);
  window.removeEventListener("keyup", onWindowKeyUp);
});
</script>

<style scoped>
.plan-confirm-page {
  position: relative;
  flex: 1;
  min-height: 0;
  height: 100%;
  gap: 0;
  overflow: hidden;
}

.confirm-alerts {
  position: absolute;
  top: 52px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 6;
  width: min(560px, calc(100% - 32px));
}

.confirm-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  height: 100%;
  background: var(--color-bg-base);
  overflow: hidden;
}

.confirm-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 44px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--color-border);
  background: var(--color-bg-base);
  flex-shrink: 0;
}

.confirm-heading {
  min-width: 0;
}

.confirm-title {
  margin: 0;
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
  font-weight: var(--font-weight-heading);
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.canvas-shell {
  position: relative;
  flex: 1;
  min-height: 0;
  width: 100%;
  overflow: hidden;
  background: #e8e8e6;
}

.plan-canvas {
  display: block;
  width: 100%;
  height: 100%;
  cursor: default;
}

.plan-canvas.panning {
  cursor: grab;
}

.plan-canvas.grabbing {
  cursor: grabbing;
}

.zoom-controls {
  position: absolute;
  right: 12px;
  bottom: 12px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 2px 8px rgba(17, 24, 39, 0.08);
  overflow: hidden;
}

.zoom-btn {
  border: 0;
  min-width: 30px;
  height: 28px;
  padding: 0 8px;
  background: transparent;
  color: var(--color-text-primary);
  font-size: var(--font-size-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}

.zoom-btn:hover:not(:disabled) {
  background: var(--color-bg-subtle);
  color: var(--color-primary);
}

.zoom-btn:disabled {
  color: var(--color-text-muted);
  cursor: not-allowed;
}

.zoom-percent {
  min-width: 52px;
  border-left: 1px solid var(--color-border);
  border-right: 1px solid var(--color-border);
}

.grid-line {
  stroke: #d4d4d1;
  stroke-width: 10;
}

.room-floor {
  stroke: none;
  cursor: pointer;
  transition: opacity 0.12s ease;
}

.room-floor:hover {
  opacity: 0.92;
  filter: brightness(0.985);
}

.room-floor.selected {
  filter: brightness(0.96);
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
  cursor: pointer;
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

@media (max-width: 900px) {
  .plan-canvas {
    height: 520px;
  }
}
</style>
