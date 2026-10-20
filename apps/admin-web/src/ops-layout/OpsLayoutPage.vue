<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />
    <el-alert v-if="notice" :title="notice" type="success" show-icon @close="notice = ''" />

    <div class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input v-model="city" placeholder="城市，例如上海" clearable style="width: 180px" size="small" @keyup.enter="search(0)" />
        <el-input v-model="keyword" placeholder="小区或户型关键词" clearable style="width: 240px" size="small" @keyup.enter="search(0)" />
        <el-button type="primary" size="small" :loading="searching" @click="search(0)">搜索户型</el-button>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="results" v-loading="searching" empty-text="没有找到户型" class="data-table" style="width: 100%">
        <el-table-column label="缩略图" width="96">
          <template #default="{ row }">
            <img v-if="row.thumbnail_url" class="plan-thumb" :src="row.thumbnail_url" alt="" />
            <span v-else class="plan-thumb-empty">无图</span>
          </template>
        </el-table-column>
        <el-table-column label="小区" min-width="160" prop="community_name" />
        <el-table-column label="户型" min-width="140" prop="name" />
        <el-table-column label="城市" width="100" prop="city" />
        <el-table-column label="面积" width="100">
          <template #default="{ row }">{{ row.area_square_meters }} ㎡</template>
        </el-table-column>
        <el-table-column label="房间" min-width="140" prop="room_summary" />
        <el-table-column label="操作" width="88" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" :disabled="opening" @click="openPlan(row)">打开</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="total > pageSize" class="table-footer">
        <el-pagination
          background
          layout="total, prev, pager, next"
          size="small"
          :current-page="start / pageSize + 1"
          :page-size="pageSize"
          :total="total"
          @current-change="changePage"
        />
      </div>
    </div>

    <div
      v-if="opening || draft"
      class="content-panel plan-editor"
      v-loading="opening"
      element-loading-text="正在读取户型结构…"
    >
      <template v-if="draft && canvas">
        <div class="panel-toolbar">
          <div>
            <h2 class="page-title">{{ planName }}</h2>
            <p class="page-subtitle">{{ dispositionText }}</p>
          </div>
          <el-button type="primary" size="small" :loading="saving" :disabled="opening" @click="save">保存布局</el-button>
        </div>
        <el-alert v-if="importWarning" :title="importWarning" type="warning" show-icon :closable="false" />
        <div class="plan-stage">
          <svg
            class="plan-canvas"
            :viewBox="canvas.viewBox"
            @pointermove="moveDrag"
            @pointerup="endDrag"
            @pointercancel="endDrag"
          >
            <g ref="canvasGroup" transform="scale(1,-1)">
              <line
                v-for="wall in canvas.walls"
                :key="wall.id"
                class="plan-wall"
                :x1="wall.x1"
                :y1="wall.y1"
                :x2="wall.x2"
                :y2="wall.y2"
                :stroke-width="wall.thickness"
              />
              <g
                v-for="item in canvas.furniture"
                :key="item.id"
                class="plan-furniture"
                :class="{ selected: item.id === selectedId }"
                :transform="`translate(${item.x} ${item.y}) rotate(${item.rotation})`"
                @pointerdown.stop.prevent="startDrag($event, item.id)"
              >
                <rect :x="-item.width / 2" :y="-item.depth / 2" :width="item.width" :height="item.depth" />
              </g>
            </g>
          </svg>
          <div class="plan-actions">
            <p v-if="selected" class="selected-label">已选 {{ labelOf(selected.categoryId) }}</p>
            <p v-else class="selected-label">点一件家具后可以拖动、旋转或删除。</p>
            <el-button size="small" :disabled="!selected" @click="rotateSelected">旋转 90°</el-button>
            <el-button size="small" :disabled="!selected" @click="removeSelected">删除</el-button>
          </div>
        </div>
      </template>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import type { components } from "../../../../packages/api-client/src/generated/schema";
import type { LayoutDraft } from "@tonycc/plan-editor";
import { ApiClientError, getErrorMessage } from "../api/client";
import { openLayout, saveLayout, searchFloorPlans } from "./client";
import { planCanvas } from "./planCanvas";

type FloorPlanSearchResult = components["schemas"]["FloorPlanSearchResult"];

const pageSize = 20;
const city = ref("");
const keyword = ref("");
const start = ref(0);
const total = ref(0);
const results = ref<FloorPlanSearchResult[]>([]);
const searching = ref(false);
const opening = ref(false);
const saving = ref(false);
const errorMessage = ref("");
const notice = ref("");
const draft = ref<LayoutDraft | null>(null);
const openedPlan = ref<FloorPlanSearchResult | null>(null);
const planName = ref("");
const revision = ref(0);
const selectedId = ref<string | null>(null);
const canvasGroup = ref<SVGGElement | null>(null);
let drag: { id: string; dx: number; dy: number } | null = null;

const canvas = computed(() => {
  revision.value;
  return draft.value ? planCanvas(draft.value.document) : null;
});

const selected = computed(() => {
  revision.value;
  if (!draft.value || !selectedId.value) return null;
  return draft.value.document.furniture[selectedId.value] ?? null;
});

const importWarning = computed(() => draft.value?.importIssues.slice(0, 3).join("；") ?? "");

const dispositionText = computed(() => {
  switch (draft.value?.seedDisposition) {
    case "applied":
      return "已载入运营保存的家具。保存时只固定改过的房间，其余房间仍按自动布局生成。";
    case "stale":
      return "已保存的布局与当前家具目录不一致，画布已改用自动布局。再次保存会覆盖旧布局。";
    case "unplaced":
      return "已保存的家具没有落在任何房间里，画布已改用自动布局。";
    default:
      return "还没有运营布局。保存时只固定改过的房间，其余房间仍按自动布局生成。";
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

async function search(nextStart = 0) {
  errorMessage.value = "";
  notice.value = "";
  if (!city.value.trim() && !keyword.value.trim()) {
    errorMessage.value = "请填写城市或关键词。";
    return;
  }
  searching.value = true;
  start.value = nextStart;
  try {
    const page = await searchFloorPlans({
      city: city.value.trim() || undefined,
      keyword: keyword.value.trim() || undefined,
      start: nextStart,
      num: pageSize,
    });
    results.value = page.items ?? [];
    total.value = page.total;
  } catch (error) {
    results.value = [];
    total.value = 0;
    errorMessage.value = getErrorMessage(error, "搜索户型失败");
  } finally {
    searching.value = false;
  }
}

function changePage(page: number) {
  void search((page - 1) * pageSize);
}

async function openPlan(plan: FloorPlanSearchResult, keepError = false) {
  if (!keepError) errorMessage.value = "";
  notice.value = "";
  opening.value = true;
  selectedId.value = null;
  drag = null;
  openedPlan.value = plan;
  try {
    draft.value = await openLayout(plan);
    planName.value = `${plan.community_name} ${plan.name}`.trim();
    revision.value += 1;
  } catch (error) {
    draft.value = null;
    errorMessage.value = getErrorMessage(error, "打开户型失败");
  } finally {
    opening.value = false;
  }
}

async function save() {
  const current = draft.value;
  const plan = openedPlan.value;
  if (!current || !plan) return;
  saving.value = true;
  errorMessage.value = "";
  notice.value = "";
  try {
    await saveLayout(current);
    revision.value += 1;
    notice.value = current.version === null ? "已清除运营布局。" : "布局已保存。";
  } catch (error) {
    if (error instanceof ApiClientError && error.statusCode === 409) {
      errorMessage.value = "这份布局刚被别人保存，已重新打开服务器上的版本。";
      await openPlan(plan, true);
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

function startDrag(event: PointerEvent, id: string) {
  const item = draft.value?.document.furniture[id];
  const point = worldPoint(event);
  if (!item || !point) return;
  selectedId.value = id;
  drag = { id, dx: point.x - item.x, dy: point.y - item.y };
  (event.currentTarget as Element).setPointerCapture?.(event.pointerId);
}

function moveDrag(event: PointerEvent) {
  if (!drag || !draft.value) return;
  const point = worldPoint(event);
  if (!point) return;
  draft.value.move(drag.id, point.x - drag.dx, point.y - drag.dy);
  revision.value += 1;
}

function endDrag() {
  drag = null;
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
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 16px;
  align-items: start;
}

.plan-canvas {
  width: 100%;
  height: 640px;
  background: #f6f4ef;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  touch-action: none;
}

.plan-wall {
  stroke: #243028;
  stroke-linecap: square;
}

.plan-furniture rect {
  fill: #d9e6dc;
  stroke: #2f6f4e;
  stroke-width: 40;
  cursor: grab;
}

.plan-furniture.selected rect {
  fill: #f6e2b8;
  stroke: #8a5a12;
}

.plan-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}

.selected-label {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--font-size-body);
  line-height: 1.5;
}

.plan-thumb {
  display: block;
  width: 72px;
  height: 54px;
  object-fit: cover;
  border-radius: 4px;
  background: #f6f4ef;
}

.plan-thumb-empty {
  color: var(--color-text-muted);
  font-size: 12px;
}

@media (max-width: 900px) {
  .plan-stage {
    grid-template-columns: 1fr;
  }

  .plan-canvas {
    height: 420px;
  }
}
</style>
