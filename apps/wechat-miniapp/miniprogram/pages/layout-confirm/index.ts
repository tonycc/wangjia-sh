import type {
  FloorPlanSearchResult,
  SelectedRoomNameOverride,
  StructureSnapshot,
  StyleTemplate,
} from "../../services/api";
import {
  createFloorplanSnapshot,
  createIdempotencyKey,
  createRenderJob,
  getErrorMessage,
  getSelectedPlan,
  getSelectedRoomNameOverrides,
  getSelectedStyleTemplate,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";
import { requestRenderDoneSubscription } from "../../services/subscribe-message";

type ViewMode = "2d" | "3d";

type LayoutRoom = {
  areaText: string;
  id: string;
  name: string;
  planStyleText: string;
  sortOrder: number;
  typeClass: string;
};

type LayoutLine = {
  id: string;
  kindClass: string;
  styleText: string;
};

type LayoutElement = {
  id: string;
  kindClass: string;
  styleText: string;
};

type LayoutFurniture = {
  id: string;
  kindClass: string;
  label: string;
  styleText: string;
};

type LayoutPreview = {
  furnitureItems: LayoutFurniture[];
  openingSegments: LayoutLine[];
  rooms: LayoutRoom[];
  structureElements: LayoutElement[];
  wallSegments: LayoutLine[];
};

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

type RoomGeometry = {
  areaText: string;
  bounds: GeometryBounds;
  id: string;
  name: string;
  points: Point2D[];
  sortOrder: number;
  typeClass: string;
};

type TouchPoint = {
  x: number;
  y: number;
};

type GestureState = {
  mode: "idle" | "rotating" | "pinching";
  pinchDistance: number;
  startPoint: TouchPoint | null;
  startRotation: number;
  startScale: number;
  startThreeRotationX: number;
  startThreeRotationZ: number;
};

const ARC_SEGMENT_COUNT = 18;
const GEOMETRY_PADDING_RATIO = 0.04;
const LAYOUT_STAGE_HEIGHT = 800;
const LAYOUT_STAGE_WIDTH = 660;
const MAX_CANVAS_SCALE = 1.8;
const MIN_CANVAS_SCALE = 0.7;
const TOUCH_ROTATION_SENSITIVITY = 0.28;
const THREE_TOUCH_PITCH_SENSITIVITY = 0.18;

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

function toPoint(value: unknown): Point2D | null {
  const point = getRecord(value);

  if (!point) {
    return null;
  }

  const x = getNumber(point.x);
  const y = getNumber(point.y);
  return x === null || y === null ? null : { x, y };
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

function toStructureElementPoints(element: Record<string, unknown>): Point2D[] {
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

function buildGeometryBounds(pointGroups: Point2D[][]): GeometryBounds | null {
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

function expandBounds(bounds: GeometryBounds): GeometryBounds {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  const padX = width * GEOMETRY_PADDING_RATIO;
  const padY = height * GEOMETRY_PADDING_RATIO;
  return {
    maxX: bounds.maxX + padX,
    maxY: bounds.maxY + padY,
    minX: bounds.minX - padX,
    minY: bounds.minY - padY,
  };
}

function toBounds(points: Point2D[]): GeometryBounds | null {
  return buildGeometryBounds([points]);
}

function toPercent(value: number): string {
  return `${Math.max(0, Math.min(100, value)).toFixed(3)}%`;
}

function toRpx(value: number): string {
  return `${value.toFixed(2)}rpx`;
}

function clampCanvasScale(scale: number): number {
  return Math.max(MIN_CANVAS_SCALE, Math.min(MAX_CANVAS_SCALE, scale));
}

function normalizeCanvasRotation(rotation: number): number {
  const normalized = rotation % 360;
  return normalized > 180 ? normalized - 360 : normalized < -180 ? normalized + 360 : normalized;
}

function toCanvasTransformStyle(scale: number, rotation: number): string {
  return `transform: scale(${clampCanvasScale(scale).toFixed(2)}) rotate(${normalizeCanvasRotation(rotation)}deg)`;
}

function toThreeTransformStyle(scale: number, rotationX: number, rotationZ: number): string {
  return [
    "transform-style: preserve-3d",
    `transform: perspective(1100rpx) scale(${clampCanvasScale(scale).toFixed(2)}) rotateX(${rotationX.toFixed(1)}deg) rotateZ(${rotationZ.toFixed(1)}deg)`,
  ].join("; ");
}

function toMappedPoint(
  point: Point2D,
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): Point2D {
  const globalWidth = globalBounds.maxX - globalBounds.minX;
  const globalHeight = globalBounds.maxY - globalBounds.minY;
  return {
    x: ((point.x - globalBounds.minX) / globalWidth) * stageWidth,
    y: ((point.y - globalBounds.minY) / globalHeight) * stageHeight,
  };
}

function toStageBox(
  bounds: GeometryBounds,
  globalBounds: GeometryBounds,
): GeometryBounds {
  const topLeft = toMappedPoint(
    { x: bounds.minX, y: bounds.minY },
    globalBounds,
    LAYOUT_STAGE_WIDTH,
    LAYOUT_STAGE_HEIGHT,
  );
  const bottomRight = toMappedPoint(
    { x: bounds.maxX, y: bounds.maxY },
    globalBounds,
    LAYOUT_STAGE_WIDTH,
    LAYOUT_STAGE_HEIGHT,
  );
  return {
    maxX: bottomRight.x,
    maxY: bottomRight.y,
    minX: topLeft.x,
    minY: topLeft.y,
  };
}

function toStageBoxStyle(bounds: GeometryBounds, globalBounds: GeometryBounds): string {
  const box = toStageBox(bounds, globalBounds);
  return [
    `left: ${toRpx(box.minX)}`,
    `top: ${toRpx(box.minY)}`,
    `width: ${toRpx(box.maxX - box.minX)}`,
    `height: ${toRpx(box.maxY - box.minY)}`,
  ].join("; ");
}

function toPolygonClipText(points: Point2D[], bounds: GeometryBounds): string {
  const width = bounds.maxX - bounds.minX;
  const height = bounds.maxY - bounds.minY;

  if (points.length < 3 || width <= 0 || height <= 0) {
    return "";
  }

  const polygon = points
    .map((point) => {
      const x = ((point.x - bounds.minX) / width) * 100;
      const y = ((point.y - bounds.minY) / height) * 100;
      return `${toPercent(x)} ${toPercent(y)}`;
    })
    .join(", ");
  return `clip-path: polygon(${polygon}); -webkit-clip-path: polygon(${polygon})`;
}

function toPolygonStyleText(points: Point2D[], globalBounds: GeometryBounds): string {
  const bounds = toBounds(points);

  if (!bounds) {
    return "";
  }

  return [
    toStageBoxStyle(bounds, globalBounds),
    toPolygonClipText(points, bounds),
  ].filter(Boolean).join("; ");
}

function toLineStyleText(
  p0: Point2D,
  p1: Point2D,
  globalBounds: GeometryBounds,
): string {
  const start = toMappedPoint(p0, globalBounds, LAYOUT_STAGE_WIDTH, LAYOUT_STAGE_HEIGHT);
  const end = toMappedPoint(p1, globalBounds, LAYOUT_STAGE_WIDTH, LAYOUT_STAGE_HEIGHT);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 0.5) {
    return "";
  }

  return [
    `left: ${toRpx(start.x)}`,
    `top: ${toRpx(start.y)}`,
    `width: ${toRpx(length)}`,
    `transform: rotate(${(Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3)}deg)`,
  ].join("; ");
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

function toRoomNameOverrideMap(overrides: SelectedRoomNameOverride[]): Map<string, string> {
  return new Map(
    overrides
      .map((override) => [override.room_id, getString(override.name)] as const)
      .filter(([, name]) => Boolean(name)),
  );
}

function getRoomSemantic(room: RoomGeometry): string {
  return `${room.name} ${room.typeClass}`.toLowerCase();
}

function toFurnitureStyle(
  room: RoomGeometry,
  globalBounds: GeometryBounds,
  xRatio: number,
  yRatio: number,
  widthRatio: number,
  heightRatio: number,
): string {
  const box = toStageBox(room.bounds, globalBounds);
  const width = Math.max((box.maxX - box.minX) * widthRatio, 20);
  const height = Math.max((box.maxY - box.minY) * heightRatio, 18);
  const left = box.minX + (box.maxX - box.minX) * xRatio - width / 2;
  const top = box.minY + (box.maxY - box.minY) * yRatio - height / 2;
  return [
    `left: ${toRpx(left)}`,
    `top: ${toRpx(top)}`,
    `width: ${toRpx(width)}`,
    `height: ${toRpx(height)}`,
  ].join("; ");
}

function toFurnitureItem(
  room: RoomGeometry,
  globalBounds: GeometryBounds,
  index: number,
  kindClass: string,
  label: string,
  ratios: [number, number, number, number],
): LayoutFurniture {
  return {
    id: `${room.id}-${kindClass}-${index}`,
    kindClass,
    label,
    styleText: toFurnitureStyle(room, globalBounds, ...ratios),
  };
}

function toRoomFurniture(room: RoomGeometry, globalBounds: GeometryBounds): LayoutFurniture[] {
  const semantic = getRoomSemantic(room);

  if (semantic.includes("kitchen") || semantic.includes("厨房")) {
    return [
      toFurnitureItem(room, globalBounds, 1, "layout-furniture-cabinet", "橱柜", [0.5, 0.16, 0.82, 0.18]),
      toFurnitureItem(room, globalBounds, 2, "layout-furniture-island", "料理台", [0.5, 0.58, 0.62, 0.2]),
    ];
  }

  if (semantic.includes("bath") || semantic.includes("卫生")) {
    return [
      toFurnitureItem(room, globalBounds, 1, "layout-furniture-shower", "淋浴", [0.3, 0.28, 0.32, 0.34]),
      toFurnitureItem(room, globalBounds, 2, "layout-furniture-vanity", "台盆", [0.72, 0.68, 0.34, 0.22]),
    ];
  }

  if (semantic.includes("balcony") || semantic.includes("阳台")) {
    return [
      toFurnitureItem(room, globalBounds, 1, "layout-furniture-chair", "休闲椅", [0.34, 0.5, 0.24, 0.32]),
      toFurnitureItem(room, globalBounds, 2, "layout-furniture-plant", "绿植", [0.72, 0.38, 0.18, 0.22]),
    ];
  }

  if (semantic.includes("study") || semantic.includes("书房")) {
    return [
      toFurnitureItem(room, globalBounds, 1, "layout-furniture-desk", "书桌", [0.5, 0.28, 0.62, 0.2]),
      toFurnitureItem(room, globalBounds, 2, "layout-furniture-cabinet", "书柜", [0.18, 0.58, 0.18, 0.5]),
    ];
  }

  if (semantic.includes("bed") || semantic.includes("卧") || semantic.includes("儿童")) {
    return [
      toFurnitureItem(room, globalBounds, 1, "layout-furniture-bed", "床", [0.48, 0.42, 0.62, 0.48]),
      toFurnitureItem(room, globalBounds, 2, "layout-furniture-wardrobe", "衣柜", [0.86, 0.44, 0.16, 0.66]),
      toFurnitureItem(room, globalBounds, 3, "layout-furniture-nightstand", "柜", [0.22, 0.34, 0.14, 0.18]),
    ];
  }

  if (semantic.includes("living") || semantic.includes("restaurant") || semantic.includes("客") || semantic.includes("餐")) {
    return [
      toFurnitureItem(room, globalBounds, 1, "layout-furniture-sofa", "沙发", [0.34, 0.58, 0.42, 0.25]),
      toFurnitureItem(room, globalBounds, 2, "layout-furniture-coffee", "茶几", [0.45, 0.44, 0.2, 0.14]),
      toFurnitureItem(room, globalBounds, 3, "layout-furniture-dining", "餐桌", [0.72, 0.52, 0.28, 0.24]),
      toFurnitureItem(room, globalBounds, 4, "layout-furniture-tv", "电视", [0.22, 0.28, 0.36, 0.1]),
    ];
  }

  return [
    toFurnitureItem(room, globalBounds, 1, "layout-furniture-carpet", "布局", [0.5, 0.5, 0.46, 0.34]),
  ];
}

function toLayoutRooms(
  sourceRooms: Record<string, unknown>[],
  roomNameOverrides: SelectedRoomNameOverride[] = [],
): RoomGeometry[] {
  const overrideNames = toRoomNameOverrideMap(roomNameOverrides);

  return sourceRooms
    .map((room, index): RoomGeometry | null => {
      const points = toRoomPoints(room);
      const bounds = toBounds(points);

      if (!bounds) {
        return null;
      }

      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type) || "";
      const roomName = overrideNames.get(id) || getString(room.name) ||
        getString(room.roomName) || "未命名空间";
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        bounds,
        id,
        name: roomName,
        points,
        sortOrder: getNumber(room.displayOrder) ?? getNumber(room.display_order) ?? index,
        typeClass: `room-type-${toClassSuffix(roomType) || "unknown"}`,
      };
    })
    .filter((room): room is RoomGeometry => room !== null)
    .sort((left, right) => left.sortOrder - right.sortOrder);
}

function toWallSegments(walls: Record<string, unknown>[], globalBounds: GeometryBounds): LayoutLine[] {
  const seenLocations = new Set<string>();
  const lines: LayoutLine[] = [];

  for (const wall of walls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenLocations.has(locationKey)) {
      continue;
    }
    seenLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${lines.length + 1}`;
    for (const [index, segment] of toSegments(toWallPoints(wall)).entries()) {
      const styleText = toLineStyleText(segment.p0, segment.p1, globalBounds);
      if (styleText) {
        lines.push({
          id: `${wallId}-${index}`,
          kindClass: "wall-line-solid",
          styleText,
        });
      }
    }
  }

  return lines;
}

function toOpeningSegments(openings: Record<string, unknown>[], globalBounds: GeometryBounds): LayoutLine[] {
  const lines: LayoutLine[] = [];

  for (const opening of openings) {
    const openingId = getString(opening.holeId) || getString(opening.id) ||
      `opening-${lines.length + 1}`;
    const kind = getString(opening.type) || getString(opening.tp) || "opening";
    const kindClass = `opening-type-${toClassSuffix(kind) || "opening"}`;
    for (const [index, segment] of toSegments(toOpeningPoints(opening)).entries()) {
      const styleText = toLineStyleText(segment.p0, segment.p1, globalBounds);
      if (styleText) {
        lines.push({
          id: `${openingId}-${index}`,
          kindClass,
          styleText,
        });
      }
    }
  }

  return lines;
}

function toStructureElements(elements: Record<string, unknown>[], globalBounds: GeometryBounds): LayoutElement[] {
  return elements
    .map((element, index): LayoutElement | null => {
      const points = toStructureElementPoints(element);
      const styleText = toPolygonStyleText(points, globalBounds);

      if (!styleText) {
        return null;
      }

      const kind = getString(element.type) || getString(element.elementType) ||
        getString(element.tp) || "element";
      return {
        id: getString(element.elementId) || getString(element.id) || `element-${index + 1}`,
        kindClass: `structure-element-${toClassSuffix(kind) || "unknown"}`,
        styleText,
      };
    })
    .filter((element): element is LayoutElement => element !== null);
}

function toLayoutPreview(
  structureSnapshot: StructureSnapshot,
  roomNameOverrides: SelectedRoomNameOverride[] = [],
): LayoutPreview {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  const sourceWalls = getRecordList(structureSnapshot.walls);
  const sourceOpenings = getRecordList(structureSnapshot.openings);
  const sourceElements = getRecordList(structureSnapshot.element_mesh_summary);
  const globalBounds = buildGeometryBounds([
    ...sourceRooms.map(toRoomPoints),
    ...sourceWalls.map(toWallPoints),
    ...sourceOpenings.map(toOpeningPoints),
    ...sourceElements.map(toStructureElementPoints),
  ]);

  if (!globalBounds) {
    return {
      furnitureItems: [],
      openingSegments: [],
      rooms: [],
      structureElements: [],
      wallSegments: [],
    };
  }

  const expandedBounds = expandBounds(globalBounds);
  const roomGeometries = toLayoutRooms(sourceRooms, roomNameOverrides);
  return {
    furnitureItems: roomGeometries.flatMap((room) => toRoomFurniture(room, expandedBounds)),
    openingSegments: toOpeningSegments(sourceOpenings, expandedBounds),
    rooms: roomGeometries.map((room) => ({
      areaText: room.areaText,
      id: room.id,
      name: room.name,
      planStyleText: toPolygonStyleText(room.points, expandedBounds),
      sortOrder: room.sortOrder,
      typeClass: room.typeClass,
    })),
    structureElements: toStructureElements(sourceElements, expandedBounds),
    wallSegments: toWallSegments(sourceWalls, expandedBounds),
  };
}

function getTouchPoint(touch: WechatMiniprogram.TouchDetail): TouchPoint {
  return {
    x: touch.pageX,
    y: touch.pageY,
  };
}

function getTouchDistance(left: TouchPoint, right: TouchPoint): number {
  const deltaX = right.x - left.x;
  const deltaY = right.y - left.y;
  return Math.sqrt(deltaX * deltaX + deltaY * deltaY);
}

function getStyleName(style: StyleTemplate | null): string {
  return style?.name ?? "已选风格";
}

Page({
  data: {
    canvasRotation: 0,
    canvasScale: 1,
    canvasTransformStyle: toCanvasTransformStyle(1, 0),
    creating: false,
    createJobIdempotencyKey: "",
    errorMessage: "",
    furnitureItems: [] as LayoutFurniture[],
    loading: false,
    openingSegments: [] as LayoutLine[],
    plan: null as FloorPlanSearchResult | null,
    rooms: [] as LayoutRoom[],
    structureElements: [] as LayoutElement[],
    style: null as StyleTemplate | null,
    styleName: "已选风格",
    threeRotationX: 58,
    threeRotationZ: -18,
    threeTransformStyle: toThreeTransformStyle(1, 58, -18),
    viewMode: "2d" as ViewMode,
    wallSegments: [] as LayoutLine[],
  },

  gestureState: {
    mode: "idle",
    pinchDistance: 0,
    startPoint: null,
    startRotation: 0,
    startScale: 1,
    startThreeRotationX: 58,
    startThreeRotationZ: -18,
  } as GestureState,

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const plan = getSelectedPlan();
    const style = getSelectedStyleTemplate();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    if (!style) {
      this.setData({ errorMessage: "请先选择装修风格" });
      return;
    }

    this.setData({
      errorMessage: "",
      plan,
      style,
      styleName: getStyleName(style),
    });
    void this.loadLayout(plan);
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    const plan = this.data.plan ?? getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      wx.stopPullDownRefresh();
      return;
    }

    try {
      await this.loadLayout(plan);
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadLayout(plan: FloorPlanSearchResult) {
    this.setData({
      errorMessage: "",
      furnitureItems: [],
      loading: true,
      openingSegments: [],
      rooms: [],
      structureElements: [],
      wallSegments: [],
    });

    try {
      const snapshots = await createFloorplanSnapshot(plan.plan_id);
      const preview = toLayoutPreview(snapshots.structure_snapshot, getSelectedRoomNameOverrides());

      if (preview.rooms.length === 0) {
        this.setData({
          errorMessage: "后端未返回可生成布局的空间数据",
          loading: false,
        });
        return;
      }

      this.setData({
        furnitureItems: preview.furnitureItems,
        loading: false,
        openingSegments: preview.openingSegments,
        rooms: preview.rooms,
        structureElements: preview.structureElements,
        wallSegments: preview.wallSegments,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型布局加载失败"),
        loading: false,
      });
    }
  },

  handleSwitchMode(event: WechatMiniprogram.TouchEvent) {
    const viewMode = String(event.currentTarget.dataset.mode ?? "");

    if (viewMode !== "2d" && viewMode !== "3d") {
      return;
    }

    this.setData({ viewMode });
  },

  handleViewportTouchStart(event: WechatMiniprogram.TouchEvent) {
    const touches = event.touches;

    if (touches.length >= 2) {
      const firstTouch = touches[0];
      const secondTouch = touches[1];

      if (!firstTouch || !secondTouch) {
        return;
      }

      this.gestureState = {
        mode: "pinching",
        pinchDistance: getTouchDistance(getTouchPoint(firstTouch), getTouchPoint(secondTouch)),
        startPoint: null,
        startRotation: this.data.canvasRotation,
        startScale: this.data.canvasScale,
        startThreeRotationX: this.data.threeRotationX,
        startThreeRotationZ: this.data.threeRotationZ,
      };
      return;
    }

    const touch = touches[0];

    if (!touch) {
      return;
    }

    this.gestureState = {
      mode: "rotating",
      pinchDistance: 0,
      startPoint: getTouchPoint(touch),
      startRotation: this.data.canvasRotation,
      startScale: this.data.canvasScale,
      startThreeRotationX: this.data.threeRotationX,
      startThreeRotationZ: this.data.threeRotationZ,
    };
  },

  handleViewportTouchMove(event: WechatMiniprogram.TouchEvent) {
    const touches = event.touches;

    if (touches.length >= 2 && this.gestureState.mode === "pinching") {
      const firstTouch = touches[0];
      const secondTouch = touches[1];

      if (!firstTouch || !secondTouch || this.gestureState.pinchDistance <= 0) {
        return;
      }

      const nextScale = this.gestureState.startScale *
        (getTouchDistance(getTouchPoint(firstTouch), getTouchPoint(secondTouch)) /
          this.gestureState.pinchDistance);
      this.updateViewportScale(nextScale);
      return;
    }

    const touch = touches[0];

    if (!touch || this.gestureState.mode !== "rotating" || !this.gestureState.startPoint) {
      return;
    }

    const currentPoint = getTouchPoint(touch);
    const deltaX = currentPoint.x - this.gestureState.startPoint.x;
    const deltaY = currentPoint.y - this.gestureState.startPoint.y;

    if (this.data.viewMode === "3d") {
      this.updateThreeTransform(
        this.gestureState.startThreeRotationX + deltaY * THREE_TOUCH_PITCH_SENSITIVITY,
        this.gestureState.startThreeRotationZ + deltaX * TOUCH_ROTATION_SENSITIVITY,
      );
      return;
    }

    this.updateCanvasTransform(this.gestureState.startScale, this.gestureState.startRotation + deltaX * TOUCH_ROTATION_SENSITIVITY);
  },

  handleViewportTouchEnd() {
    this.gestureState = {
      mode: "idle",
      pinchDistance: 0,
      startPoint: null,
      startRotation: this.data.canvasRotation,
      startScale: this.data.canvasScale,
      startThreeRotationX: this.data.threeRotationX,
      startThreeRotationZ: this.data.threeRotationZ,
    };
  },

  updateViewportScale(scale: number) {
    if (this.data.viewMode === "3d") {
      this.updateThreeTransform(this.data.threeRotationX, this.data.threeRotationZ, scale);
      return;
    }

    this.updateCanvasTransform(scale, this.data.canvasRotation);
  },

  updateCanvasTransform(scale: number, rotation: number) {
    const canvasScale = clampCanvasScale(scale);
    const canvasRotation = normalizeCanvasRotation(rotation);

    this.setData({
      canvasRotation,
      canvasScale,
      canvasTransformStyle: toCanvasTransformStyle(canvasScale, canvasRotation),
    });
  },

  updateThreeTransform(rotationX: number, rotationZ: number, scale?: number) {
    const canvasScale = clampCanvasScale(scale ?? this.data.canvasScale);
    const threeRotationX = Math.max(34, Math.min(72, rotationX));
    const threeRotationZ = normalizeCanvasRotation(rotationZ);

    this.setData({
      canvasScale,
      threeRotationX,
      threeRotationZ,
      threeTransformStyle: toThreeTransformStyle(canvasScale, threeRotationX, threeRotationZ),
    });
  },

  async handleCreateRenderJob() {
    const plan = this.data.plan;
    const style = this.data.style;

    if (this.data.creating || this.data.loading || this.data.rooms.length === 0) {
      return;
    }

    if (!plan || !style) {
      this.setData({ errorMessage: "请先选择户型和风格" });
      return;
    }

    const idempotencyKey =
      this.data.createJobIdempotencyKey || createIdempotencyKey("miniapp-layout-confirm-render-job");

    this.setData({
      createJobIdempotencyKey: idempotencyKey,
      creating: true,
      errorMessage: "",
    });

    try {
      const job = await createRenderJob(
        {
          plan_id: plan.plan_id,
          room_name_overrides: getSelectedRoomNameOverrides(),
          style_template_id: style.id,
        },
        { idempotencyKey },
      );

      saveLatestRenderJob(job);
      this.setData({ createJobIdempotencyKey: "" });
      await requestRenderDoneSubscription();
      wx.navigateTo({
        url: `/pages/render-wait/index?jobId=${encodeURIComponent(job.id)}`,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "渲染任务创建失败"),
      });
    } finally {
      this.setData({ creating: false });
    }
  },
});
