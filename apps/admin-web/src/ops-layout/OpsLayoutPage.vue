<template>
  <section class="ops-page">
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon @close="errorMessage = ''" />

    <div class="content-panel filter-panel">
      <div class="filter-bar">
        <el-input
          v-model="listKeyword"
          placeholder="搜索已保存的小区或户型"
          clearable
          style="width: 280px"
          size="small"
          @keyup.enter="searchSaved"
          @clear="searchSaved"
        />
        <el-button type="primary" size="small" :loading="listing" @click="searchSaved">查询</el-button>
        <el-button type="primary" size="small" class="create-button" @click="openAddDialog">添加户型</el-button>
      </div>
    </div>

    <div class="content-panel">
      <el-table :data="savedRows" v-loading="listing" empty-text="暂无已保存的户型布局" class="data-table" style="width: 100%">
        <el-table-column label="户型图" width="176">
          <template #default="{ row }">
            <button type="button" class="plan-thumb-button" :aria-label="`预览 ${row.name}`" @click="openPreview(row)">
              <img v-if="row.thumbnail_url" class="plan-thumb" :src="row.thumbnail_url" alt="" loading="lazy" />
              <span v-else class="plan-thumb-empty">无图</span>
            </button>
          </template>
        </el-table-column>
        <el-table-column label="户型" min-width="180">
          <template #default="{ row }">
            <div class="stack-cell">
              <strong class="plan-name">{{ row.name }}</strong>
              <span v-if="planLocation(row)">{{ planLocation(row) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="面积 / 房间" width="152">
          <template #default="{ row }">
            <div class="stack-cell">
              <span class="plan-area">{{ row.area_square_meters }} ㎡</span>
              <span>{{ row.room_summary }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="家具数" width="104" prop="furniture_count" />
        <el-table-column label="更新时间" width="174">
          <template #default="{ row }"><span class="plan-time">{{ formatTime(row.updated_at) }}</span></template>
        </el-table-column>
        <el-table-column label="操作" width="132" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(toSearchResult(row))">编辑</el-button>
            <el-button link type="danger" size="small" @click="confirmDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="savedTotal > 0" class="table-footer">
        <span class="footer-total">共 {{ savedTotal }} 条</span>
        <el-pagination
          v-if="savedTotal > pageSize"
          background
          layout="prev, pager, next"
          size="small"
          :current-page="savedStart / pageSize + 1"
          :page-size="pageSize"
          :total="savedTotal"
          @current-change="changeSavedPage"
        />
      </div>
    </div>

    <el-dialog
      v-model="addDialogVisible"
      title="户型库"
      width="960px"
      class="floorplan-library-dialog"
      destroy-on-close
      @closed="resetAddDialog"
    >
      <div class="library-toolbar">
        <div class="library-search">
          <button type="button" class="city-trigger" @click="toggleCityPicker">
            <span>{{ selectedCityLabel }}</span>
            <span class="city-divider" />
          </button>
          <el-input
            v-model="addKeyword"
            class="library-keyword"
            maxlength="20"
            show-word-limit
            placeholder="请输入楼盘、小区名"
            clearable
            @clear="onKeywordCleared"
            @keyup.enter="searchCommunitiesByKeyword"
          />
          <el-button type="primary" :loading="searchingCommunities || searchingPlans" :icon="Search" @click="searchCommunitiesByKeyword" />
        </div>
        <p v-if="libraryStage === 'plans'" class="library-total">共 {{ libraryTotal }} 个户型符合筛选条件</p>
      </div>

      <div v-if="cityPickerOpen" class="city-picker" v-loading="areasLoading">
        <div class="city-picker-head">
          <span>当前定位 {{ stripCitySuffix(selectedCityName) || "未选择" }}</span>
          <el-button link type="primary" size="small" :loading="areasLoading" @click="loadAreas">重新定位</el-button>
        </div>
        <div class="city-section">
          <h4>热门城市</h4>
          <div class="city-chip-grid">
            <button
              v-for="city in popularCities"
              :key="city.id"
              type="button"
              class="city-chip"
              :class="{ active: city.id === selectedCityId }"
              @click="pickCity(city)"
            >
              {{ stripCitySuffix(city.name) }}
            </button>
          </div>
        </div>
        <div class="city-index-row">
          <div class="letter-strip">
            <button
              v-for="letter in LETTERS"
              :key="letter"
              type="button"
              class="letter-btn"
              :class="{ active: activeLetter === letter }"
              @click="activeLetter = letter"
            >
              {{ letter }}
            </button>
          </div>
          <el-input
            v-model="cityFilter"
            size="small"
            clearable
            placeholder="搜索城市"
            style="width: 160px"
          />
        </div>
        <div class="city-groups">
          <div v-for="group in filteredCityGroups" :key="group.letter" class="city-group">
            <h4>{{ group.letter }}</h4>
            <div class="city-chip-grid">
              <button
                v-for="city in group.cities"
                :key="city.id"
                type="button"
                class="city-chip"
                :class="{ active: city.id === selectedCityId }"
                @click="pickCity(city)"
              >
                {{ stripCitySuffix(city.name) }}
              </button>
            </div>
          </div>
          <p v-if="!filteredCityGroups.length" class="city-empty">没有匹配的城市</p>
        </div>
      </div>

      <div v-else-if="libraryStage === 'communities'" class="community-panel" v-loading="searchingCommunities">
        <button
          v-for="item in communityResults"
          :key="item.community_id"
          type="button"
          class="community-row"
          @click="selectCommunity(item)"
        >
          <span class="community-city">{{ item.city_name || selectedCityLabel }}</span>
          <span class="community-name">{{ item.name }}</span>
        </button>
        <p v-if="!searchingCommunities && !communityResults.length" class="city-empty">没有匹配的小区，请换个关键词</p>
      </div>

      <div v-else-if="libraryStage === 'plans'" class="plan-panel" v-loading="searchingPlans">
        <div class="plan-filters">
          <div class="filter-row">
            <span class="filter-label">房型</span>
            <button
              v-for="item in ROOM_FILTERS"
              :key="String(item.value)"
              type="button"
              class="filter-chip"
              :class="{ active: roomFilter === item.value }"
              @click="setRoomFilter(item.value)"
            >
              {{ item.label }}
            </button>
          </div>
          <div class="filter-row">
            <span class="filter-label">面积</span>
            <button
              v-for="item in AREA_FILTERS"
              :key="String(item.value)"
              type="button"
              class="filter-chip"
              :class="{ active: areaFilter === item.value }"
              @click="setAreaFilter(item.value)"
            >
              {{ item.label }}
            </button>
          </div>
        </div>
        <div class="plan-grid">
          <button
            v-for="row in libraryResults"
            :key="row.plan_id"
            type="button"
            class="plan-card"
            @click="openFromLibrary(row)"
          >
            <div class="plan-card-thumb">
              <img v-if="row.thumbnail_url" :src="row.thumbnail_url" alt="" />
              <span v-else>无缩略图</span>
            </div>
            <div class="plan-card-body">
              <div class="plan-card-title">
                <span>{{ row.community_name }}</span>
                <span class="plan-card-tag">标准</span>
              </div>
              <p class="plan-card-meta">{{ row.room_summary }} | {{ row.area_square_meters }}m²</p>
              <p class="plan-card-loc">{{ row.province ? `${row.province} ` : "" }}{{ row.city }}</p>
            </div>
          </button>
        </div>
        <p v-if="!searchingPlans && !libraryResults.length" class="city-empty">该小区暂无符合条件的户型</p>
        <div v-if="libraryTotal > pageSize" class="table-footer">
          <el-pagination
            background
            layout="prev, pager, next"
            size="small"
            :current-page="libraryStart / pageSize + 1"
            :page-size="pageSize"
            :total="libraryTotal"
            @current-change="changeLibraryPage"
          />
        </div>
      </div>

      <div v-else class="library-hint">
        <p>选择城市后输入小区名搜索，先选小区再浏览户型图。</p>
      </div>
    </el-dialog>

    <el-drawer
      v-model="previewVisible"
      :title="previewTitle"
      direction="rtl"
      size="72%"
      destroy-on-close
      @closed="resetPreview"
    >
      <div v-loading="previewLoading" class="preview-body" element-loading-text="正在加载户型布局…">
        <el-alert
          v-if="previewError"
          :title="previewError"
          type="error"
          show-icon
          :closable="false"
          class="preview-error"
        />
        <template v-else-if="previewCanvas">
          <div class="preview-toolbar">
            <el-button type="primary" size="small" @click="editFromPreview">在新窗口编辑</el-button>
          </div>
          <div class="canvas-shell">
            <svg class="plan-canvas" :viewBox="previewCanvas.viewBox">
              <defs>
                <pattern
                  id="list-wood-grain"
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
                <pattern id="list-tile-floor" patternUnits="userSpaceOnUse" width="220" height="220">
                  <rect width="220" height="220" fill="#f7f8f8" />
                  <path
                    d="M0 0 H220 M0 110 H220 M0 220 H220 M0 0 V220 M110 0 V220 M220 0 V220"
                    stroke="#e6e8e7"
                    stroke-width="6"
                    fill="none"
                  />
                </pattern>
              </defs>
              <g transform="scale(1,-1)">
                <line
                  v-for="(line, index) in previewGrid.vertical"
                  :key="`gv-${index}`"
                  class="grid-line"
                  :x1="line.x1"
                  :y1="line.y1"
                  :x2="line.x2"
                  :y2="line.y2"
                />
                <line
                  v-for="(line, index) in previewGrid.horizontal"
                  :key="`gh-${index}`"
                  class="grid-line"
                  :x1="line.x1"
                  :y1="line.y1"
                  :x2="line.x2"
                  :y2="line.y2"
                />
                <path
                  v-for="room in previewCanvas.rooms"
                  :key="`floor-${room.id}`"
                  class="room-floor"
                  :d="room.path"
                  :fill="previewRoomFill(room)"
                />
                <path
                  v-for="wall in previewCanvas.walls"
                  :key="`wall-${wall.id}`"
                  class="wall-fill"
                  :d="wall.path"
                  :fill="wall.fill"
                />
                <path
                  v-for="pillar in previewCanvas.pillars"
                  :key="`pillar-${pillar.id}`"
                  class="wall-fill"
                  :d="pillar.path"
                  :fill="pillar.fill"
                />
                <path
                  v-for="opening in previewCanvas.openings"
                  :key="`clear-${opening.id}`"
                  class="opening-clear"
                  :d="opening.clearPath"
                />
                <path
                  v-for="opening in previewCanvas.openings"
                  :key="`lines-${opening.id}`"
                  class="opening-line"
                  :d="opening.lines.join('')"
                  fill="none"
                />
                <path
                  v-for="opening in previewCanvas.openings.filter((item) => item.arcPath)"
                  :key="`arc-${opening.id}`"
                  class="door-arc"
                  :d="opening.arcPath"
                  fill="none"
                />
                <path
                  v-for="opening in previewCanvas.openings.filter((item) => item.leafPath)"
                  :key="`leaf-${opening.id}`"
                  class="door-leaf"
                  :d="opening.leafPath"
                  fill="none"
                />
                <g
                  v-for="item in previewCanvas.furniture"
                  :key="item.id"
                  :transform="`translate(${item.x} ${item.y}) rotate(${item.rotation})`"
                >
                  <g :transform="`translate(${-item.width / 2} ${-item.depth / 2})`">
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
                </g>
                <g
                  v-for="room in previewCanvas.rooms"
                  :key="`label-${room.id}`"
                  :transform="`translate(${room.labelX} ${room.labelY}) scale(1,-1)`"
                >
                  <text class="room-name" text-anchor="middle" dominant-baseline="auto" y="-20">{{ room.name }}</text>
                  <text class="room-area" text-anchor="middle" dominant-baseline="hanging" y="24">{{ room.areaText }}</text>
                </g>
              </g>
            </svg>
          </div>
        </template>
      </div>
    </el-drawer>
  </section>
</template>

<script setup lang="ts">
import { Search } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import type { components } from "../../../../packages/api-client/src/generated/schema";
import type { LayoutDraft } from "@tonycc/plan-editor";
import { getErrorMessage } from "../api/client";
import {
  createDraftFromSession,
  deleteSavedLayout,
  listFloorPlanAreas,
  listSavedLayouts,
  preparePlanSession,
  searchCommunities,
  searchFloorPlans,
  toSearchResult,
  type FloorPlanCommunitySearchResult,
  type OpsPlanLayoutListItem,
} from "./client";
import {
  LETTERS,
  cityInitial,
  matchesPopular,
  stripCitySuffix,
  type CatalogCity,
} from "./cityCatalog";
import { openPlanWindow } from "./handoff";
import {
  AREA_FILTERS,
  ROOM_FILTERS,
  type AreaFilterValue,
  type RoomFilterValue,
} from "./libraryFilters";
import { planCanvas, type PlanCanvasModel } from "./planCanvas";
import type { StructureRoomFill } from "./structureCanvas";

type FloorPlanSearchResult = components["schemas"]["FloorPlanSearchResult"];
type LibraryStage = "idle" | "communities" | "plans";

const pageSize = 20;
const listKeyword = ref("");
/** 已提交查询的关键词；翻页和自动刷新沿用它，不带入尚未查询的输入。 */
const appliedKeyword = ref("");
const savedStart = ref(0);
const savedTotal = ref(0);
const savedRows = ref<OpsPlanLayoutListItem[]>([]);
const listing = ref(false);
/** 每次主动加载递增，用来丢弃更早发出的后台刷新结果。 */
let loadVersion = 0;
let refreshing = false;

const addDialogVisible = ref(false);
const cityPickerOpen = ref(true);
const libraryStage = ref<LibraryStage>("idle");
const areasLoading = ref(false);
const catalogCities = ref<CatalogCity[]>([]);
const selectedCityId = ref<number | null>(null);
const selectedCityName = ref("");
const cityFilter = ref("");
const activeLetter = ref<string>("A");
const addKeyword = ref("");
const communityResults = ref<FloorPlanCommunitySearchResult[]>([]);
const selectedCommunity = ref<FloorPlanCommunitySearchResult | null>(null);
const searchingCommunities = ref(false);
const searchingPlans = ref(false);
const libraryStart = ref(0);
const libraryTotal = ref(0);
const libraryResults = ref<FloorPlanSearchResult[]>([]);
const roomFilter = ref<RoomFilterValue>(null);
const areaFilter = ref<AreaFilterValue>(null);

const errorMessage = ref("");

const previewVisible = ref(false);
const previewLoading = ref(false);
const previewError = ref("");
const previewPlan = ref<FloorPlanSearchResult | null>(null);
const previewDraft = ref<LayoutDraft | null>(null);

const previewCanvas = computed<PlanCanvasModel | null>(() =>
  previewDraft.value ? planCanvas(previewDraft.value.document) : null,
);

const previewTitle = computed(() => {
  const plan = previewPlan.value;
  if (!plan) return "户型布局";
  return `${plan.community_name || ""} ${plan.name}`.trim() || "户型布局";
});

const previewGrid = computed(() => {
  const model = previewCanvas.value;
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
  for (let x = startX; x <= maxX + step; x += step) vertical.push({ x1: x, y1: minY, x2: x, y2: maxY });
  for (let y = startY; y <= maxY + step; y += step) horizontal.push({ x1: minX, y1: y, x2: maxX, y2: y });
  return { vertical, horizontal };
});

function previewRoomFill(room: StructureRoomFill): string {
  if (room.wood) return "url(#list-wood-grain)";
  if (room.tile) return "url(#list-tile-floor)";
  return room.fill;
}

const selectedCityLabel = computed(() => stripCitySuffix(selectedCityName.value) || "选择城市");

const popularCities = computed(() => catalogCities.value.filter((city) => matchesPopular(city.name)));

const filteredCityGroups = computed(() => {
  const needle = cityFilter.value.trim().toLowerCase();
  const letter = activeLetter.value;
  const groups = new Map<string, CatalogCity[]>();
  for (const city of catalogCities.value) {
    if (needle && !city.name.toLowerCase().includes(needle) && !stripCitySuffix(city.name).toLowerCase().includes(needle)) {
      continue;
    }
    const initial = cityInitial(city.name);
    if (letter === "港澳台") {
      if (!["香港", "澳门", "台湾"].some((name) => city.name.includes(name) || city.provinceName.includes(name))) continue;
    } else if (letter && initial !== letter) {
      continue;
    }
    const key = initial === "#" ? "其他" : initial;
    const list = groups.get(key) ?? [];
    list.push(city);
    groups.set(key, list);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([groupLetter, cities]) => ({ letter: groupLetter, cities }));
});

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function planLocation(row: OpsPlanLayoutListItem): string {
  return [row.community_name, row.city].filter(Boolean).join(" · ");
}

function searchSaved() {
  appliedKeyword.value = listKeyword.value.trim();
  return loadSaved(0);
}

async function loadSaved(nextStart = 0) {
  errorMessage.value = "";
  listing.value = true;
  loadVersion += 1;
  savedStart.value = nextStart;
  try {
    const page = await listSavedLayouts({
      keyword: appliedKeyword.value || undefined,
      start: nextStart,
      num: pageSize,
    });
    const items = page.items ?? [];
    // 末页最后一条被删除后，退回仍有数据的最后一页。
    if (!items.length && page.total > 0 && nextStart > 0) {
      await loadSaved(Math.min(nextStart - pageSize, Math.floor((page.total - 1) / pageSize) * pageSize));
      return;
    }
    savedRows.value = items;
    savedTotal.value = page.total;
  } catch (error) {
    savedRows.value = [];
    savedTotal.value = 0;
    errorMessage.value = getErrorMessage(error, "加载已保存布局失败");
  } finally {
    listing.value = false;
  }
}

function changeSavedPage(page: number) {
  void loadSaved((page - 1) * pageSize);
}

async function loadAreas() {
  areasLoading.value = true;
  try {
    const catalog = await listFloorPlanAreas();
    const cities: CatalogCity[] = [];
    for (const province of catalog.provinces ?? []) {
      for (const city of province.cities ?? []) {
        cities.push({
          id: city.id,
          name: city.name,
          provinceId: province.id,
          provinceName: province.name,
        });
      }
    }
    catalogCities.value = cities;
    if (!selectedCityId.value && cities.length) {
      const preferred =
        cities.find((city) => matchesPopular(city.name) && city.name.includes("上海"))
        ?? popularCities.value[0]
        ?? cities[0];
      selectedCityId.value = preferred.id;
      selectedCityName.value = preferred.name;
    }
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "加载城市目录失败");
  } finally {
    areasLoading.value = false;
  }
}

function openAddDialog() {
  addDialogVisible.value = true;
  cityPickerOpen.value = true;
  libraryStage.value = "idle";
  if (!catalogCities.value.length) void loadAreas();
}

function resetAddDialog() {
  cityPickerOpen.value = true;
  libraryStage.value = "idle";
  cityFilter.value = "";
  addKeyword.value = "";
  communityResults.value = [];
  selectedCommunity.value = null;
  libraryResults.value = [];
  libraryTotal.value = 0;
  libraryStart.value = 0;
  roomFilter.value = null;
  areaFilter.value = null;
}

function toggleCityPicker() {
  cityPickerOpen.value = !cityPickerOpen.value;
  if (cityPickerOpen.value) libraryStage.value = "idle";
}

function pickCity(city: CatalogCity) {
  selectedCityId.value = city.id;
  selectedCityName.value = city.name;
  cityPickerOpen.value = false;
  communityResults.value = [];
  selectedCommunity.value = null;
  libraryResults.value = [];
  libraryStage.value = addKeyword.value.trim().length >= 2 ? "communities" : "idle";
  if (addKeyword.value.trim().length >= 2) void searchCommunitiesByKeyword();
}

function onKeywordCleared() {
  communityResults.value = [];
  selectedCommunity.value = null;
  libraryResults.value = [];
  libraryTotal.value = 0;
  libraryStage.value = "idle";
}

async function searchCommunitiesByKeyword() {
  errorMessage.value = "";
  const keyword = addKeyword.value.trim();
  if (!selectedCityId.value) {
    errorMessage.value = "请先选择城市。";
    cityPickerOpen.value = true;
    return;
  }
  if (keyword.length < 2) {
    errorMessage.value = "请输入至少 2 个字的小区名。";
    return;
  }
  cityPickerOpen.value = false;
  selectedCommunity.value = null;
  libraryResults.value = [];
  libraryTotal.value = 0;
  searchingCommunities.value = true;
  libraryStage.value = "communities";
  try {
    communityResults.value = await searchCommunities({
      area_id: selectedCityId.value,
      keyword,
    });
  } catch (error) {
    communityResults.value = [];
    errorMessage.value = getErrorMessage(error, "搜索小区失败");
  } finally {
    searchingCommunities.value = false;
  }
}

async function selectCommunity(community: FloorPlanCommunitySearchResult) {
  selectedCommunity.value = community;
  addKeyword.value = community.name.slice(0, 20);
  roomFilter.value = null;
  areaFilter.value = null;
  await loadCommunityPlans(0);
}

async function loadCommunityPlans(nextStart = 0) {
  const community = selectedCommunity.value;
  if (!community || !selectedCityId.value) return;
  errorMessage.value = "";
  searchingPlans.value = true;
  libraryStage.value = "plans";
  libraryStart.value = nextStart;
  try {
    const page = await searchFloorPlans({
      area_id: selectedCityId.value,
      community_id: community.community_id || undefined,
      keyword: community.name,
      community: community.name,
      spec_type: roomFilter.value ?? undefined,
      area_type: areaFilter.value ?? undefined,
      start: nextStart,
      num: pageSize,
    });
    libraryResults.value = page.items ?? [];
    libraryTotal.value = page.total;
  } catch (error) {
    libraryResults.value = [];
    libraryTotal.value = 0;
    errorMessage.value = getErrorMessage(error, "搜索户型失败");
  } finally {
    searchingPlans.value = false;
  }
}

function setRoomFilter(value: RoomFilterValue) {
  roomFilter.value = value;
  void loadCommunityPlans(0);
}

function setAreaFilter(value: AreaFilterValue) {
  areaFilter.value = value;
  void loadCommunityPlans(0);
}

function changeLibraryPage(page: number) {
  void loadCommunityPlans((page - 1) * pageSize);
}

function openFromLibrary(plan: FloorPlanSearchResult) {
  addDialogVisible.value = false;
  openPlanWindow(`/supply/admin/plan-layouts/confirm?plan=${planQuery(plan)}`);
}

function planQuery(plan: FloorPlanSearchResult): string {
  return encodeURIComponent(JSON.stringify(plan));
}

/** 右侧抽屉预览已保存的户型布局图。 */
async function openPreview(row: OpsPlanLayoutListItem) {
  errorMessage.value = "";
  previewError.value = "";
  previewPlan.value = toSearchResult(row);
  previewDraft.value = null;
  previewVisible.value = true;
  previewLoading.value = true;
  try {
    const session = await preparePlanSession(toSearchResult(row));
    previewDraft.value = createDraftFromSession(session);
  } catch (error) {
    previewError.value = getErrorMessage(error, "打开户型布局失败");
  } finally {
    previewLoading.value = false;
  }
}

function resetPreview() {
  previewPlan.value = null;
  previewDraft.value = null;
  previewError.value = "";
}

function editFromPreview() {
  if (!previewPlan.value) return;
  openEdit(previewPlan.value);
}

/** 新窗口直接打开布局编辑页，可调整家具并保存。 */
function openEdit(plan: FloorPlanSearchResult) {
  errorMessage.value = "";
  openPlanWindow(`/supply/admin/plan-layouts/edit?plan=${planQuery(plan)}`);
}

async function confirmDelete(row: OpsPlanLayoutListItem) {
  try {
    await ElMessageBox.confirm(
      `确定删除「${row.community_name || ""} ${row.name}」的运营布局吗？删除后小程序将不再使用这份家具布局。`,
      "删除户型布局",
      { type: "warning", confirmButtonText: "删除", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  try {
    await deleteSavedLayout(row.layout_id, row.version);
    ElMessage.success("已删除运营布局。");
    if (previewVisible.value && previewPlan.value?.plan_id === row.plan_id) {
      previewVisible.value = false;
    }
    await loadSaved(savedStart.value);
  } catch (error) {
    errorMessage.value = getErrorMessage(error, "删除布局失败");
  }
}

/** 编辑在新窗口完成，切回本页时同步最新结果；失败时保留现有列表。 */
async function refreshOnReturn() {
  if (document.visibilityState !== "visible" || listing.value || refreshing) return;
  const version = loadVersion;
  refreshing = true;
  try {
    const page = await listSavedLayouts({
      keyword: appliedKeyword.value || undefined,
      start: savedStart.value,
      num: pageSize,
    });
    if (version !== loadVersion) return;
    if (!page.items?.length && page.total > 0) {
      await loadSaved(0);
      return;
    }
    savedRows.value = page.items ?? [];
    savedTotal.value = page.total;
  } catch {
    // 后台刷新失败不打断当前操作。
  } finally {
    refreshing = false;
  }
}

onMounted(() => {
  void loadSaved(0);
  document.addEventListener("visibilitychange", refreshOnReturn);
});

onBeforeUnmount(() => {
  document.removeEventListener("visibilitychange", refreshOnReturn);
});
</script>

<style scoped>
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.create-button {
  margin-left: auto;
}

.data-table :deep(.el-table__cell) {
  vertical-align: middle;
}

.plan-thumb-button {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 120px;
  height: 85px;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-tag);
  background: var(--color-bg-base);
  cursor: pointer;
}

.plan-thumb-button:hover,
.plan-thumb-button:focus-visible {
  border-color: var(--color-primary);
}

.plan-thumb {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.plan-thumb-empty {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.plan-name {
  color: var(--color-text-heading);
  font-weight: var(--font-weight-title);
}

.plan-area {
  color: var(--color-text-primary);
}

.plan-time {
  white-space: nowrap;
}

.library-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin-bottom: 16px;
}

.library-search {
  display: flex;
  align-items: stretch;
  gap: 0;
  flex: 1;
  min-width: 320px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  overflow: hidden;
  background: var(--color-bg-surface, #fff);
}

.library-total {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--font-size-body);
  white-space: nowrap;
}

.library-hint {
  padding: 24px 8px;
  color: var(--color-text-muted);
}

.city-trigger {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 0 14px;
  border: 0;
  background: transparent;
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
  cursor: pointer;
  white-space: nowrap;
}

.city-divider {
  width: 1px;
  height: 18px;
  background: var(--color-border);
}

.library-keyword {
  flex: 1;
}

.library-keyword :deep(.el-input__wrapper) {
  box-shadow: none !important;
  border-radius: 0;
}

.library-search > .el-button {
  border-radius: 0;
  height: auto;
}

.city-picker {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  padding: 16px;
  background: var(--color-bg-surface, #fff);
  max-height: 520px;
  overflow: auto;
}

.city-picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
  color: var(--color-text-secondary);
}

.city-section h4,
.city-group h4 {
  margin: 0 0 10px;
  color: var(--color-text-heading);
  font-size: var(--font-size-body);
}

.city-chip-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(72px, 1fr));
  gap: 8px;
  margin-bottom: 16px;
}

.city-chip {
  border: 1px solid var(--color-border);
  border-radius: 6px;
  background: #fff;
  padding: 8px 6px;
  cursor: pointer;
  color: var(--color-text-primary);
  font-size: 13px;
}

.city-chip.active,
.city-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.city-index-row {
  display: flex;
  gap: 12px;
  align-items: center;
  margin-bottom: 14px;
}

.letter-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  flex: 1;
}

.letter-btn {
  border: 0;
  background: transparent;
  color: var(--color-text-secondary);
  cursor: pointer;
  padding: 2px 4px;
  font-size: 12px;
}

.letter-btn.active,
.letter-btn:hover {
  color: var(--color-primary);
}

.city-empty {
  margin: 0;
  padding: 16px 4px;
  color: var(--color-text-muted);
}

.community-panel {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  max-height: 480px;
  overflow: auto;
  background: #fff;
}

.community-row {
  display: grid;
  grid-template-columns: 120px minmax(0, 1fr);
  gap: 16px;
  width: 100%;
  padding: 14px 18px;
  border: 0;
  border-bottom: 1px solid var(--color-border);
  background: transparent;
  text-align: left;
  cursor: pointer;
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
}

.community-row:last-child {
  border-bottom: 0;
}

.community-row:hover {
  background: var(--color-bg-muted, #f7f8fa);
}

.community-city {
  color: var(--color-text-secondary);
}

.community-name {
  font-weight: 500;
}

.plan-filters {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 16px;
}

.filter-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.filter-label {
  width: 40px;
  color: var(--color-text-secondary);
  font-size: 13px;
}

.filter-chip {
  border: 0;
  border-radius: 4px;
  background: transparent;
  padding: 4px 10px;
  cursor: pointer;
  color: var(--color-text-primary);
  font-size: 13px;
}

.filter-chip.active {
  background: var(--color-primary);
  color: #fff;
}

.plan-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.plan-card {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: #fff;
  padding: 0;
  overflow: hidden;
  text-align: left;
  cursor: pointer;
  color: inherit;
}

.plan-card:hover {
  border-color: var(--color-primary);
}

.plan-card:disabled {
  opacity: 0.6;
  cursor: wait;
}

.plan-card-thumb {
  height: 140px;
  background: #f3f4f6;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--color-text-muted);
  font-size: 12px;
}

.plan-card-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.plan-card-body {
  padding: 10px 12px 12px;
}

.plan-card-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
  color: var(--color-text-heading);
}

.plan-card-tag {
  border-radius: 3px;
  background: #eef0f3;
  color: var(--color-text-secondary);
  font-size: 12px;
  font-weight: 400;
  padding: 1px 6px;
}

.plan-card-meta,
.plan-card-loc {
  margin: 6px 0 0;
  color: var(--color-text-secondary);
  font-size: 12px;
  line-height: 1.4;
}

@media (max-width: 1100px) {
  .plan-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .create-button {
    margin-left: 0;
  }
}

.preview-body {
  min-height: 360px;
}

.preview-error {
  margin-bottom: 12px;
}

.preview-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 12px;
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
  height: min(70vh, 720px);
}

.grid-line {
  stroke: #d4d4d1;
  stroke-width: 10;
}

.room-floor,
.wall-fill {
  stroke: none;
}

.opening-clear {
  fill: #f6f1e8;
  stroke: none;
}

.opening-line {
  stroke: #6d736d;
  stroke-width: 26;
  stroke-linecap: square;
}

.door-arc,
.door-leaf {
  stroke: #8a9089;
  stroke-width: 32;
  stroke-linecap: round;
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
</style>
