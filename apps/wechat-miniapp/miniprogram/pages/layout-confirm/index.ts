import type {
  FloorPlanSearchResult,
  SelectedRoomNameOverride,
  StructureSnapshot,
  StyleTemplate,
} from "../../services/api";
import { createScopedThreejs } from "threejs-miniprogram";
import {
  createFloorplanSnapshot,
  createIdempotencyKey,
  createRenderJob,
  generateColoredPreview,
  getErrorMessage,
  getSelectedPlan,
  getSelectedRoomNameOverrides,
  getSelectedStyleTemplate,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";
import { requestRenderDoneSubscription } from "../../services/subscribe-message";

type ColoredOverlayRoom = {
  id: string;
  name: string;
  areaText: string;
  leftPct: number;
  topPct: number;
};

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
  bounds: GeometryBounds;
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
  threeSceneData: ThreeSceneData | null;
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

type ThreeFloor = {
  areaText: string;
  id: string;
  name: string;
  points: Point2D[];
  roomId: string;
};

type ThreeWall = {
  bottom: number;
  id: string;
  p0: Point2D;
  p1: Point2D;
  top: number;
};

type ThreeFurniture = {
  bounds: GeometryBounds;
  id: string;
  kindClass: string;
  label: string;
};

type ThreeSceneData = {
  bounds: GeometryBounds;
  floors: ThreeFloor[];
  furnitureItems: ThreeFurniture[];
  walls: ThreeWall[];
};

type ThreeRuntime = {
  camera: {
    updateProjectionMatrix(): void;
    zoom: number;
  };
  modelGroup: {
    rotation: {
      set(x: number, y: number, z: number): void;
    };
  };
  renderer: {
    render(scene: unknown, camera: unknown): void;
  };
  scene: unknown;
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
const LAYOUT_WEBGL_STAGE_HEIGHT = 800;
const LAYOUT_WEBGL_STAGE_WIDTH = 660;
const MAX_CANVAS_SCALE = 1.8;
const MIN_CANVAS_SCALE = 0.7;
const TOUCH_ROTATION_SENSITIVITY = 0.28;
const THREE_TOUCH_PITCH_SENSITIVITY = 0.18;
const THREE_CAMERA_HEIGHT = 5.2;
const THREE_CAMERA_WIDTH = 6.8;
const THREE_FLOOR_THICKNESS = 0.035;
const THREE_FURNITURE_BASE_HEIGHT = 0.18;
const THREE_WALL_THICKNESS = 0.07;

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

function toFurnitureBounds(
  room: RoomGeometry,
  xRatio: number,
  yRatio: number,
  widthRatio: number,
  heightRatio: number,
): GeometryBounds {
  const roomWidth = room.bounds.maxX - room.bounds.minX;
  const roomHeight = room.bounds.maxY - room.bounds.minY;
  const width = Math.max(roomWidth * widthRatio, 1);
  const height = Math.max(roomHeight * heightRatio, 1);
  const centerX = room.bounds.minX + roomWidth * xRatio;
  const centerY = room.bounds.minY + roomHeight * yRatio;
  return {
    maxX: centerX + width / 2,
    maxY: centerY + height / 2,
    minX: centerX - width / 2,
    minY: centerY - height / 2,
  };
}

function toFurnitureItem(
  room: RoomGeometry,
  globalBounds: GeometryBounds,
  index: number,
  kindClass: string,
  label: string,
  ratios: [number, number, number, number],
): LayoutFurniture {
  const bounds = toFurnitureBounds(room, ...ratios);
  return {
    bounds,
    id: `${room.id}-${kindClass}-${index}`,
    kindClass,
    label,
    styleText: toStageBoxStyle(bounds, globalBounds),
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

function toThreeWalls(walls: Record<string, unknown>[]): ThreeWall[] {
  const seenLocations = new Set<string>();
  const threeWalls: ThreeWall[] = [];

  for (const wall of walls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenLocations.has(locationKey)) {
      continue;
    }
    seenLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${threeWalls.length + 1}`;
    for (const [index, segment] of toSegments(toWallPoints(wall)).entries()) {
      threeWalls.push({
        bottom: 0,
        id: `${wallId}-${index}`,
        p0: segment.p0,
        p1: segment.p1,
        top: 0,
      });
    }
  }

  return threeWalls;
}

function toThreeSceneData(
  bounds: GeometryBounds,
  rooms: RoomGeometry[],
  walls: Record<string, unknown>[],
  furnitureItems: LayoutFurniture[],
): ThreeSceneData {
  return {
    bounds,
    floors: rooms
      .filter((room) => room.points.length >= 3)
      .map((room) => ({
        areaText: room.areaText,
        id: `${room.id}-floor`,
        name: room.name,
        points: room.points,
        roomId: room.id,
      })),
    furnitureItems: furnitureItems.map((item) => ({
      bounds: item.bounds,
      id: item.id,
      kindClass: item.kindClass,
      label: item.label,
    })),
    walls: toThreeWalls(walls),
  };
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
      threeSceneData: null,
      wallSegments: [],
    };
  }

  const expandedBounds = expandBounds(globalBounds);
  const roomGeometries = toLayoutRooms(sourceRooms, roomNameOverrides);
  const furnitureItems = roomGeometries.flatMap((room) => toRoomFurniture(room, expandedBounds));
  return {
    furnitureItems,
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
    threeSceneData: toThreeSceneData(expandedBounds, roomGeometries, sourceWalls, furnitureItems),
    wallSegments: toWallSegments(sourceWalls, expandedBounds),
  };
}

function getThreeWorldScale(bounds: GeometryBounds): number {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return 5.2 / Math.max(width, height);
}

function getThreeDefaultTop(bounds: GeometryBounds): number {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return Math.max(width, height) * 0.24;
}

function toThreePoint(point: Point2D, bounds: GeometryBounds, scale: number): { x: number; z: number } {
  const centerX = (bounds.minX + bounds.maxX) / 2;
  const centerY = (bounds.minY + bounds.maxY) / 2;
  return {
    x: (point.x - centerX) * scale,
    z: (point.y - centerY) * scale,
  };
}

function toThreeHeight(value: number, scale: number): number {
  return Math.max(0, value * scale);
}

function toThreeBox(bounds: GeometryBounds, sceneBounds: GeometryBounds, scale: number): GeometryBounds {
  const min = toThreePoint({ x: bounds.minX, y: bounds.minY }, sceneBounds, scale);
  const max = toThreePoint({ x: bounds.maxX, y: bounds.maxY }, sceneBounds, scale);
  return {
    maxX: Math.max(min.x, max.x),
    maxY: Math.max(min.z, max.z),
    minX: Math.min(min.x, max.x),
    minY: Math.min(min.z, max.z),
  };
}

function getThreeFurnitureHeight(kindClass: string): number {
  if (kindClass.includes("wardrobe") || kindClass.includes("cabinet")) {
    return THREE_FURNITURE_BASE_HEIGHT * 2.2;
  }

  if (kindClass.includes("tv")) {
    return THREE_FURNITURE_BASE_HEIGHT * 0.8;
  }

  if (kindClass.includes("bed") || kindClass.includes("sofa")) {
    return THREE_FURNITURE_BASE_HEIGHT * 1.25;
  }

  return THREE_FURNITURE_BASE_HEIGHT;
}

function getThreeFurnitureColor(kindClass: string): number {
  if (kindClass.includes("sofa")) {
    return 0xaa7b67;
  }

  if (kindClass.includes("bed")) {
    return 0x8b7b69;
  }

  if (kindClass.includes("dining") || kindClass.includes("coffee")) {
    return 0x8e6f4f;
  }

  if (kindClass.includes("shower") || kindClass.includes("vanity")) {
    return 0xb8c4c1;
  }

  if (kindClass.includes("plant") || kindClass.includes("chair")) {
    return 0x8f8a6d;
  }

  return 0x7b6a58;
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
    coloredImageUrl: "",
    coloredOverlayRooms: [] as ColoredOverlayRoom[],
    coloredCompass: null as { leftPct: number; topPct: number } | null,
    coloredLoading: false,
    coloredError: "",
    threeRotationX: 58,
    threeRotationZ: -18,
    threeSceneData: null as ThreeSceneData | null,
    threeTransformStyle: toThreeTransformStyle(1, 58, -18),
    productCategories: [] as Array<{
      id: string;
      name: string;
      products: Array<{ iconClass: string; id: string; name: string }>;
    }>,
    productPanelVisible: false,
    selectedProductId: "",
    spacePanelVisible: false,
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

  threeRuntime: null as ThreeRuntime | null,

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

  onShow() {
    const plan = this.data.plan;
    if (!plan) {
      return;
    }
    const style = getSelectedStyleTemplate();
    if (style && style.id !== this.data.style?.id) {
      this.setData({ style, styleName: getStyleName(style) });
      void this.loadColoredPreview(plan, style);
    }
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
    this.threeRuntime = null;
    this.setData({
      errorMessage: "",
      furnitureItems: [],
      loading: true,
      openingSegments: [],
      rooms: [],
      structureElements: [],
      threeSceneData: null,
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
        threeSceneData: preview.threeSceneData,
        wallSegments: preview.wallSegments,
      }, () => {
        if (this.data.viewMode === "3d") {
          this.renderThreeLayout();
        }
      });

      const style = this.data.style;
      if (style) {
        void this.loadColoredPreview(plan, style);
      }
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型布局加载失败"),
        loading: false,
      });
    }
  },

  async loadColoredPreview(plan: FloorPlanSearchResult, style: StyleTemplate) {
    this.setData({ coloredLoading: true, coloredError: "", coloredImageUrl: "" });
    try {
      const preview = await generateColoredPreview(
        plan.plan_id,
        style.id,
        getSelectedRoomNameOverrides(),
      );
      const width = preview.canvas.width || 1;
      const height = preview.canvas.height || 1;
      const rooms: ColoredOverlayRoom[] = preview.overlay.rooms.map((room) => ({
        id: room.id,
        name: room.name,
        areaText: room.area_text,
        leftPct: (room.cx / width) * 100,
        topPct: (room.cy / height) * 100,
      }));
      this.setData({
        coloredImageUrl: preview.image_url,
        coloredOverlayRooms: rooms,
        coloredCompass: {
          leftPct: (preview.overlay.compass.cx / width) * 100,
          topPct: (preview.overlay.compass.cy / height) * 100,
        },
        coloredLoading: false,
      });
    } catch (error) {
      this.setData({
        coloredError: getErrorMessage(error, "彩平图生成失败"),
        coloredLoading: false,
      });
    }
  },

  handleSwitchStyle() {
    wx.navigateBack({ delta: 1 });
  },

  handleToggleSpacePanel() {
    this.setData({ spacePanelVisible: !this.data.spacePanelVisible });
  },

  handleSelectSpace(event: WechatMiniprogram.TouchEvent) {
    const roomId = String(event.currentTarget.dataset.roomId ?? "");
    if (roomId) {
      wx.showToast({ title: `已选择空间`, icon: "none", duration: 1200 });
    }
    this.setData({ spacePanelVisible: false });
  },

  handleToggleProductPanel() {
    if (this.data.productCategories.length === 0) {
      this.setData({
        productCategories: [
          {
            id: "floor",
            name: "地面材料",
            products: [
              { iconClass: "icon-floor-wood", id: "floor-wood", name: "实木地板" },
              { iconClass: "icon-floor-tile", id: "floor-tile", name: "瓷砖" },
              { iconClass: "icon-floor-stone", id: "floor-stone", name: "大理石" },
              { iconClass: "icon-floor-laminate", id: "floor-laminate", name: "复合地板" },
            ],
          },
          {
            id: "wall",
            name: "墙面材料",
            products: [
              { iconClass: "icon-wall-paint", id: "wall-paint", name: "乳胶漆" },
              { iconClass: "icon-wall-paper", id: "wall-paper", name: "壁纸" },
              { iconClass: "icon-wall-panel", id: "wall-panel", name: "护墙板" },
              { iconClass: "icon-wall-tile", id: "wall-tile", name: "墙砖" },
            ],
          },
          {
            id: "furniture",
            name: "家具",
            products: [
              { iconClass: "icon-furniture-sofa", id: "furniture-sofa", name: "沙发" },
              { iconClass: "icon-furniture-bed", id: "furniture-bed", name: "床" },
              { iconClass: "icon-furniture-table", id: "furniture-table", name: "餐桌" },
              { iconClass: "icon-furniture-cabinet", id: "furniture-cabinet", name: "衣柜" },
            ],
          },
        ],
      });
    }
    this.setData({ productPanelVisible: !this.data.productPanelVisible });
  },

  handleSelectProduct(event: WechatMiniprogram.TouchEvent) {
    const productId = String(event.currentTarget.dataset.productId ?? "");
    const productName = String(event.currentTarget.dataset.productName ?? "");
    this.setData({ selectedProductId: productId });
    wx.showToast({ title: `已选择${productName}`, icon: "none", duration: 1200 });
  },

  handleSwitchMode(event: WechatMiniprogram.TouchEvent) {
    const viewMode = String(event.currentTarget.dataset.mode ?? "");

    if (viewMode !== "2d" && viewMode !== "3d") {
      return;
    }

    this.setData({ viewMode }, () => {
      if (viewMode === "3d") {
        this.renderThreeLayout();
      }
    });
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
    this.updateThreeViewport(canvasScale, threeRotationX, threeRotationZ);
  },

  updateThreeViewport(scale: number, rotationX: number, rotationZ: number) {
    if (!this.threeRuntime) {
      this.renderThreeLayout();
      return;
    }

    this.threeRuntime.camera.zoom = scale;
    this.threeRuntime.camera.updateProjectionMatrix();
    this.threeRuntime.modelGroup.rotation.set(
      (rotationX * Math.PI) / 180,
      (rotationZ * Math.PI) / 180,
      0,
    );
    this.threeRuntime.renderer.render(this.threeRuntime.scene, this.threeRuntime.camera);
  },

  renderThreeLayout() {
    if (this.data.viewMode !== "3d" || !this.data.threeSceneData) {
      return;
    }

    wx.nextTick(() => {
      wx.createSelectorQuery()
        .select("#layout-webgl")
        .fields({ node: true, size: true })
        .exec((results) => {
          const result = results[0] as { height?: number; node?: { height: number; width: number }; width?: number } | undefined;
          const canvas = result?.node;

          if (!canvas || !this.data.threeSceneData) {
            return;
          }

          const pixelRatio = wx.getSystemInfoSync().pixelRatio;
          const canvasWidth = Math.max(1, Math.round(result?.width ?? LAYOUT_WEBGL_STAGE_WIDTH));
          const canvasHeight = Math.max(1, Math.round(result?.height ?? LAYOUT_WEBGL_STAGE_HEIGHT));
          canvas.width = Math.round(canvasWidth * pixelRatio);
          canvas.height = Math.round(canvasHeight * pixelRatio);

          const THREE = createScopedThreejs(canvas);
          const scene = new THREE.Scene();
          const camera = new THREE.OrthographicCamera(
            -THREE_CAMERA_WIDTH / 2,
            THREE_CAMERA_WIDTH / 2,
            THREE_CAMERA_HEIGHT / 2,
            -THREE_CAMERA_HEIGHT / 2,
            0.1,
            100,
          );
          camera.position.set(4.8, 4.2, 5.6);
          camera.lookAt(0, 0, 0);
          camera.zoom = this.data.canvasScale;
          camera.updateProjectionMatrix();

          const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, canvas });
          renderer.setPixelRatio(pixelRatio);
          renderer.setSize(canvasWidth, canvasHeight);
          renderer.setClearColor(0xf7f8fa, 0);

          scene.add(new THREE.AmbientLight(0xffffff, 0.76));
          const light = new THREE.DirectionalLight(0xffffff, 0.92);
          light.position.set(3.6, 7.2, 4.8);
          scene.add(light);

          const sceneData = this.data.threeSceneData;
          const modelGroup = new THREE.Group();
          const worldScale = getThreeWorldScale(sceneData.bounds);
          const defaultTop = getThreeDefaultTop(sceneData.bounds);
          const floorMaterial = new THREE.MeshLambertMaterial({
            color: 0xead9ba,
            side: THREE.DoubleSide,
          });
          const wallMaterial = new THREE.MeshLambertMaterial({ color: 0x58605a });
          const edgeMaterial = new THREE.LineBasicMaterial({ color: 0x323833 });

          const addEdges = (
            geometry: InstanceType<typeof THREE.BoxGeometry>,
            target: InstanceType<typeof THREE.Mesh>,
          ) => {
            const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geometry), edgeMaterial);
            edges.position.set(
              target.position.x as number,
              target.position.y as number,
              target.position.z as number,
            );
            edges.rotation.set(
              target.rotation.x as number,
              target.rotation.y as number,
              target.rotation.z as number,
            );
            modelGroup.add(edges);
          };

          const addSegmentBox = (segment: ThreeWall) => {
            const start = toThreePoint(segment.p0, sceneData.bounds, worldScale);
            const end = toThreePoint(segment.p1, sceneData.bounds, worldScale);
            const deltaX = end.x - start.x;
            const deltaZ = end.z - start.z;
            const length = Math.max(Math.sqrt(deltaX * deltaX + deltaZ * deltaZ), 0.02);
            const rawTop = segment.top > segment.bottom ? segment.top : defaultTop;
            const bottom = toThreeHeight(segment.bottom, worldScale);
            const height = Math.max(toThreeHeight(rawTop - segment.bottom, worldScale), 0.1);
            const geometry = new THREE.BoxGeometry(length, height, THREE_WALL_THICKNESS);
            const mesh = new THREE.Mesh(geometry, wallMaterial);
            mesh.position.set((start.x + end.x) / 2, bottom + height / 2, (start.z + end.z) / 2);
            mesh.rotation.set(0, -Math.atan2(deltaZ, deltaX), 0);
            modelGroup.add(mesh);
            addEdges(geometry, mesh);
          };

          const addFurnitureBox = (item: ThreeFurniture) => {
            const box = toThreeBox(item.bounds, sceneData.bounds, worldScale);
            const width = Math.max(box.maxX - box.minX, 0.08);
            const depth = Math.max(box.maxY - box.minY, 0.08);
            const height = getThreeFurnitureHeight(item.kindClass);
            const material = new THREE.MeshLambertMaterial({
              color: getThreeFurnitureColor(item.kindClass),
            });
            const geometry = new THREE.BoxGeometry(width, height, depth);
            const mesh = new THREE.Mesh(geometry, material);
            mesh.position.set(
              (box.minX + box.maxX) / 2,
              THREE_FLOOR_THICKNESS + height / 2,
              (box.minY + box.maxY) / 2,
            );
            modelGroup.add(mesh);
            addEdges(geometry, mesh);
          };

          for (const floor of sceneData.floors) {
            const firstPoint = floor.points[0];

            if (!firstPoint) {
              continue;
            }

            const firstWorldPoint = toThreePoint(firstPoint, sceneData.bounds, worldScale);
            const shape = new THREE.Shape();
            shape.moveTo(firstWorldPoint.x, firstWorldPoint.z);
            for (const point of floor.points.slice(1)) {
              const worldPoint = toThreePoint(point, sceneData.bounds, worldScale);
              shape.lineTo(worldPoint.x, worldPoint.z);
            }
            shape.lineTo(firstWorldPoint.x, firstWorldPoint.z);

            const geometry = new THREE.ShapeGeometry(shape);
            const mesh = new THREE.Mesh(geometry, floorMaterial);
            mesh.rotation.set(-Math.PI / 2, 0, 0);
            mesh.position.set(0, THREE_FLOOR_THICKNESS, 0);
            modelGroup.add(mesh);
          }

          for (const wall of sceneData.walls) {
            addSegmentBox(wall);
          }

          for (const furniture of sceneData.furnitureItems) {
            addFurnitureBox(furniture);
          }

          modelGroup.rotation.set(
            (this.data.threeRotationX * Math.PI) / 180,
            (this.data.threeRotationZ * Math.PI) / 180,
            0,
          );
          scene.add(modelGroup);
          renderer.render(scene, camera);
          this.threeRuntime = {
            camera,
            modelGroup,
            renderer,
            scene,
          };
        });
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
