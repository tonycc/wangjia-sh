<template>
  <div class="structure-preview">
    <div class="structure-preview-stage">
      <svg
        v-if="view.hasGeometry"
        class="structure-svg"
        :viewBox="`0 0 ${SVG_WIDTH} ${SVG_HEIGHT}`"
        aria-label="户型 mesh 结构预览"
        role="img"
      >
        <g>
          <polygon
            v-for="room in view.rooms"
            :key="room.id"
            class="structure-room"
            :points="room.pointsText"
          />
        </g>
        <g>
          <polygon
            v-for="element in view.elements"
            :key="element.id"
            class="structure-element"
            :class="`structure-element-${element.kindClass}`"
            :points="element.pointsText"
          />
        </g>
        <g>
          <line
            v-for="wall in view.walls"
            :key="wall.id"
            class="structure-wall"
            :x1="wall.p0.x"
            :x2="wall.p1.x"
            :y1="wall.p0.y"
            :y2="wall.p1.y"
          />
        </g>
        <g>
          <line
            v-for="opening in view.openings"
            :key="opening.id"
            class="structure-opening"
            :class="`structure-opening-${opening.kindClass}`"
            :x1="opening.p0.x"
            :x2="opening.p1.x"
            :y1="opening.p0.y"
            :y2="opening.p1.y"
          />
        </g>
        <g>
          <g v-for="room in view.rooms" :key="`${room.id}-label`" class="structure-room-label">
            <text :x="room.label.x" :y="room.label.y - 5">{{ room.name }}</text>
            <text class="structure-room-area" :x="room.label.x" :y="room.label.y + 12">
              {{ room.areaText || "面积未返回" }}
            </text>
          </g>
        </g>
      </svg>
      <div v-else class="structure-empty">暂无可绘制的 mesh 数据</div>
    </div>

    <div class="structure-facts">
      <div class="structure-fact">
        <span>空间</span>
        <strong>{{ view.counts.rooms }}</strong>
      </div>
      <div class="structure-fact">
        <span>墙体</span>
        <strong>{{ view.counts.walls }}</strong>
      </div>
      <div class="structure-fact">
        <span>门窗</span>
        <strong>{{ view.counts.openings }}</strong>
      </div>
      <div class="structure-fact">
        <span>结构件</span>
        <strong>{{ view.counts.elements }}</strong>
      </div>
    </div>

    <div class="structure-summary">
      <div class="structure-summary-title">结构数据摘要</div>
      <ul v-if="view.summaryRows.length > 0" class="compact-list">
        <li v-for="row in view.summaryRows" :key="row.id" class="structure-summary-row">
          <span>{{ row.label }}</span>
          <strong>{{ row.value }}</strong>
        </li>
      </ul>
      <div v-else class="muted">后端未返回可读的空间/结构件摘要。</div>
      <a
        v-if="structure?.raw_snapshot_url"
        class="raw-link"
        :href="structure.raw_snapshot_url"
        rel="noreferrer"
        target="_blank"
      >
        查看 mesh 原始快照
      </a>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";

import type { RenderJob } from "../../api/client";

type StructureSnapshot = RenderJob["structure_snapshot"];

type Point2D = {
  x: number;
  y: number;
};

type GeometryBounds = {
  maxX: number;
  maxY: number;
  minX: number;
  minY: number;
};

type PreviewPolygon = {
  areaText: string;
  id: string;
  kindClass: string;
  label: Point2D;
  name: string;
  pointsText: string;
};

type PreviewLine = {
  id: string;
  kindClass: string;
  p0: Point2D;
  p1: Point2D;
};

type PreviewSummaryRow = {
  id: string;
  label: string;
  value: string;
};

const SVG_WIDTH = 720;
const SVG_HEIGHT = 420;
const SVG_PADDING = 28;
const ARC_SEGMENT_COUNT = 18;

const props = defineProps<{
  structure: StructureSnapshot;
}>();

const view = computed(() => buildStructureView(props.structure));

function getRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null ? value as Record<string, unknown> : null;
}

function getArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function getRecordList(value: unknown): Record<string, unknown>[] {
  return getArray(value)
    .map((item) => getRecord(item))
    .filter((item): item is Record<string, unknown> => item !== null);
}

function getString(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function getNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }

  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  return null;
}

function toPoint(value: unknown): Point2D | null {
  const point = getRecord(value);

  if (!point) {
    return null;
  }

  const x = getNumber(point.x);
  const y = getNumber(point.y);
  return x === null || y === null ? null : { x, y };
}

function pointsEqual(left: Point2D, right: Point2D): boolean {
  return Math.abs(left.x - right.x) < 0.001 && Math.abs(left.y - right.y) < 0.001;
}

function pushPoint(points: Point2D[], point: Point2D): void {
  const lastPoint = points[points.length - 1];

  if (!lastPoint || !pointsEqual(lastPoint, point)) {
    points.push(point);
  }
}

function toArcPoints(curve: Record<string, unknown>): Point2D[] {
  const circle = getRecord(curve.circle);
  const center = toPoint(circle?.c);
  const radius = getNumber(circle?.r);
  const start = getNumber(curve.s);
  let end = getNumber(curve.e);

  if (!center || radius === null || start === null || end === null || radius <= 0) {
    return [];
  }

  if (end < start) {
    end += Math.PI * 2;
  }

  const points: Point2D[] = [];
  for (let index = 0; index <= ARC_SEGMENT_COUNT; index += 1) {
    const angle = start + ((end - start) * index) / ARC_SEGMENT_COUNT;
    points.push({
      x: center.x + radius * Math.cos(angle),
      y: center.y + radius * Math.sin(angle),
    });
  }
  return points;
}

function toCurvePoints(curveValue: unknown): Point2D[] {
  const curve = getRecord(curveValue);

  if (!curve) {
    return [];
  }

  if (getString(curve.tp) === "ARC2") {
    return toArcPoints(curve);
  }

  const p0 = toPoint(curve.p0);
  const p1 = toPoint(curve.p1);
  return [p0, p1].filter((point): point is Point2D => point !== null);
}

function toCurveLoopPoints(loopValue: unknown): Point2D[] {
  const loop = getRecord(loopValue);
  const points: Point2D[] = [];

  if (!loop) {
    return points;
  }

  for (const curveValue of getArray(loop.curves)) {
    for (const point of toCurvePoints(curveValue)) {
      pushPoint(points, point);
    }
  }

  return points;
}

function toRoomPoints(room: Record<string, unknown>): Point2D[] {
  return toCurveLoopPoints(room.roomContour);
}

function toWallPoints(wall: Record<string, unknown>): Point2D[] {
  return toCurvePoints(wall.location);
}

function toElementPoints(element: Record<string, unknown>): Point2D[] {
  return toCurveLoopPoints(element.geomLoop2d);
}

function toOpeningPoints(opening: Record<string, unknown>): Point2D[] {
  const points: Point2D[] = [];

  for (const segmentInfo of getRecordList(opening.segmentInfos)) {
    const curve3d = getRecord(segmentInfo.curve3d);
    for (const curveValue of getArray(curve3d?.curves)) {
      for (const point of toCurvePoints(curveValue)) {
        pushPoint(points, point);
      }
    }
  }

  return points;
}

function buildBounds(pointGroups: Point2D[][]): GeometryBounds | null {
  const points = pointGroups.flat();

  if (points.length === 0) {
    return null;
  }

  return {
    maxX: Math.max(...points.map((point) => point.x)),
    maxY: Math.max(...points.map((point) => point.y)),
    minX: Math.min(...points.map((point) => point.x)),
    minY: Math.min(...points.map((point) => point.y)),
  };
}

function mapPoint(point: Point2D, bounds: GeometryBounds): Point2D {
  const sourceWidth = Math.max(bounds.maxX - bounds.minX, 1);
  const sourceHeight = Math.max(bounds.maxY - bounds.minY, 1);
  const scale = Math.min(
    (SVG_WIDTH - SVG_PADDING * 2) / sourceWidth,
    (SVG_HEIGHT - SVG_PADDING * 2) / sourceHeight,
  );
  const offsetX = (SVG_WIDTH - sourceWidth * scale) / 2;
  const offsetY = (SVG_HEIGHT - sourceHeight * scale) / 2;

  return {
    x: offsetX + (point.x - bounds.minX) * scale,
    y: offsetY + (point.y - bounds.minY) * scale,
  };
}

function toPointsText(points: Point2D[], bounds: GeometryBounds): string {
  return points
    .map((point) => {
      const mapped = mapPoint(point, bounds);
      return `${mapped.x.toFixed(2)},${mapped.y.toFixed(2)}`;
    })
    .join(" ");
}

function toLabelPoint(points: Point2D[], bounds: GeometryBounds): Point2D {
  const mapped = points.map((point) => mapPoint(point, bounds));
  const sum = mapped.reduce(
    (accumulator, point) => ({
      x: accumulator.x + point.x,
      y: accumulator.y + point.y,
    }),
    { x: 0, y: 0 },
  );

  return {
    x: sum.x / Math.max(mapped.length, 1),
    y: sum.y / Math.max(mapped.length, 1),
  };
}

function toSegments(points: Point2D[]): Array<{ p0: Point2D; p1: Point2D }> {
  const segments: Array<{ p0: Point2D; p1: Point2D }> = [];

  for (let index = 1; index < points.length; index += 1) {
    const p0 = points[index - 1];
    const p1 = points[index];

    if (!pointsEqual(p0, p1)) {
      segments.push({ p0, p1 });
    }
  }

  return segments;
}

function toClassSuffix(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-zA-Z0-9-]/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

function formatAreaText(area: number | null): string {
  return area === null ? "" : `${area.toFixed(2)}㎡`;
}

function getElementLabel(kind: string): string {
  const labelMap: Record<string, string> = {
    beam: "梁",
    chimney: "烟道",
    floorHole: "楼板洞口",
    pillar: "结构柱",
  };
  return labelMap[kind] ?? (kind || "结构件");
}

function buildStructureView(structure: StructureSnapshot) {
  const rooms = getRecordList(structure?.rooms);
  const walls = getRecordList(structure?.walls);
  const openings = getRecordList(structure?.openings);
  const elements = getRecordList(structure?.element_mesh_summary);
  const bounds = buildBounds([
    ...rooms.map(toRoomPoints),
    ...walls.map(toWallPoints),
    ...openings.map(toOpeningPoints),
    ...elements.map(toElementPoints),
  ]);

  if (!bounds) {
    return {
      counts: {
        elements: 0,
        openings: 0,
        rooms: 0,
        walls: 0,
      },
      elements: [] as PreviewPolygon[],
      hasGeometry: false,
      openings: [] as PreviewLine[],
      rooms: [] as PreviewPolygon[],
      summaryRows: [] as PreviewSummaryRow[],
      walls: [] as PreviewLine[],
    };
  }

  const previewRooms = rooms
    .map((room, index): PreviewPolygon | null => {
      const points = toRoomPoints(room);

      if (points.length < 3) {
        return null;
      }

      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type);
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        id,
        kindClass: toClassSuffix(roomType) || "unknown",
        label: toLabelPoint(points, bounds),
        name: getString(room.name) || getString(room.roomName) || "未命名空间",
        pointsText: toPointsText(points, bounds),
      };
    })
    .filter((room): room is PreviewPolygon => room !== null);

  const seenWallLocations = new Set<string>();
  const previewWalls = walls.flatMap((wall, wallIndex): PreviewLine[] => {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenWallLocations.has(locationKey)) {
      return [];
    }
    seenWallLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${wallIndex + 1}`;
    return toSegments(toWallPoints(wall)).map((segment, segmentIndex) => ({
      id: `${wallId}-${segmentIndex}`,
      kindClass: "wall",
      p0: mapPoint(segment.p0, bounds),
      p1: mapPoint(segment.p1, bounds),
    }));
  });

  const previewOpenings = openings.flatMap((opening, openingIndex): PreviewLine[] => {
    const openingId = getString(opening.holeId) || getString(opening.id) || `opening-${openingIndex + 1}`;
    const kind = getString(opening.type) || getString(opening.tp) || "opening";
    return toSegments(toOpeningPoints(opening)).map((segment, segmentIndex) => ({
      id: `${openingId}-${segmentIndex}`,
      kindClass: toClassSuffix(kind) || "opening",
      p0: mapPoint(segment.p0, bounds),
      p1: mapPoint(segment.p1, bounds),
    }));
  });

  const previewElements = elements
    .map((element, index): PreviewPolygon | null => {
      const points = toElementPoints(element);

      if (points.length < 3) {
        return null;
      }

      const kind = getString(element.type) || getString(element.elementType) ||
        getString(element.pillarType) || getString(element.tp) || "element";
      return {
        areaText: "",
        id: getString(element.elementId) || getString(element.id) || `element-${index + 1}`,
        kindClass: toClassSuffix(kind) || "element",
        label: toLabelPoint(points, bounds),
        name: getElementLabel(kind),
        pointsText: toPointsText(points, bounds),
      };
    })
    .filter((element): element is PreviewPolygon => element !== null);

  return {
    counts: {
      elements: elements.length,
      openings: openings.length,
      rooms: rooms.length,
      walls: walls.length,
    },
    elements: previewElements,
    hasGeometry: true,
    openings: previewOpenings,
    rooms: previewRooms,
    summaryRows: [
      ...previewRooms.map((room) => ({
        id: room.id,
        label: room.name,
        value: room.areaText || "面积未返回",
      })),
      ...previewElements.map((element) => ({
        id: element.id,
        label: element.name,
        value: element.id,
      })),
    ],
    walls: previewWalls,
  };
}
</script>

<style scoped>
.structure-preview {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) 280px;
  gap: 18px;
}

.structure-preview-stage {
  min-height: 360px;
  overflow: hidden;
  background:
    linear-gradient(#e6ece8 1px, transparent 1px),
    linear-gradient(90deg, #e6ece8 1px, transparent 1px),
    #f7f9f6;
  background-size: 28px 28px;
  border: 1px solid #d7e2d9;
  border-radius: 8px;
}

.structure-svg {
  display: block;
  width: 100%;
  height: 360px;
}

.structure-room {
  fill: #fffdf7;
  stroke: #d7d2c7;
  stroke-width: 1.5;
}

.structure-wall {
  stroke: #3e4742;
  stroke-linecap: round;
  stroke-width: 8;
}

.structure-opening {
  stroke: #e4a451;
  stroke-linecap: round;
  stroke-width: 7;
}

.structure-opening-window {
  stroke: #62b5da;
}

.structure-element {
  fill: rgb(87 98 91 / 28%);
  stroke: #56625b;
  stroke-width: 2;
}

.structure-element-beam {
  fill: rgb(231 157 63 / 24%);
  stroke: #b97828;
}

.structure-element-floorhole {
  fill: rgb(255 255 255 / 58%);
  stroke-dasharray: 6 5;
}

.structure-room-label text {
  fill: #202722;
  font-size: 13px;
  font-weight: 700;
  text-anchor: middle;
}

.structure-room-label .structure-room-area {
  fill: #667166;
  font-size: 11px;
  font-weight: 600;
}

.structure-empty {
  display: grid;
  min-height: 360px;
  place-items: center;
  color: #667166;
  font-size: 13px;
}

.structure-facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.structure-fact {
  min-height: 78px;
  padding: 12px;
  background: #f8faf7;
  border: 1px solid #dde5d9;
  border-radius: 8px;
}

.structure-fact span {
  display: block;
  color: #667166;
  font-size: 12px;
}

.structure-fact strong {
  display: block;
  margin-top: 10px;
  color: #1f6f52;
  font-size: 24px;
  line-height: 1;
}

.structure-summary {
  grid-column: 2;
  min-width: 0;
}

.structure-summary-title {
  margin: 4px 0 10px;
  font-size: 13px;
  font-weight: 700;
}

.structure-summary-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid #edf1ec;
  color: #4e5b51;
  font-size: 12px;
}

.structure-summary-row strong {
  color: #202722;
  font-weight: 700;
  white-space: nowrap;
}

.raw-link {
  display: inline-flex;
  margin-top: 12px;
  color: #1f6f52;
  font-size: 12px;
  font-weight: 700;
}
</style>
