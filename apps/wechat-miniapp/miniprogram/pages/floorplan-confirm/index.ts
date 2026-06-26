import type { FloorPlanSearchResult, StructureSnapshot } from "../../services/api";
import { createScopedThreejs } from "threejs-miniprogram";
import {
  createFloorplanSnapshot,
  getErrorMessage,
  getSelectedPlan,
  saveSelectedRoomNameOverrides,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";

type ViewMode = "2d" | "3d";

type ConfirmRoom = {
  id: string;
  name: string;
  areaText: string;
  planStyleText: string;
  sortOrder: number;
  structureStyleText: string;
  typeClass: string;
};

type PlanLine = {
  id: string;
  kindClass: string;
  styleText: string;
};

type PlanElement = {
  id: string;
  kindClass: string;
  styleText: string;
};

type StructureFace = {
  areaText: string;
  id: string;
  kindClass: string;
  name: string;
  roomId: string;
  styleText: string;
};

type ConfirmStructure = {
  openingSegments: PlanLine[];
  rooms: ConfirmRoom[];
  structureFaces: StructureFace[];
  structureElements: PlanElement[];
  wallSegments: PlanLine[];
};

type Point2D = {
  x: number;
  y: number;
};

type Point3D = Point2D & {
  z: number;
};

type GeometryBounds = {
  maxX: number;
  maxY: number;
  minX: number;
  minY: number;
};

type GeometryBounds3D = GeometryBounds & {
  maxZ: number;
  minZ: number;
};

type ProjectionBounds = {
  maxX: number;
  maxY: number;
  minX: number;
  minY: number;
};

type RawStructureFace = {
  areaText?: string;
  id: string;
  kindClass: string;
  name?: string;
  points: Point3D[];
  roomId?: string;
  sortOrder: number;
};

type TouchPoint = {
  x: number;
  y: number;
};

type GestureState = {
  mode: "idle" | "pending-rotation" | "rotating" | "pinching";
  pinchDistance: number;
  startPoint: TouchPoint | null;
  startRotation: number;
  startScale: number;
  startThreeRotationX: number;
  startThreeRotationY: number;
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

type ThreeOpening = ThreeWall & {
  kind: string;
};

type ThreeElement = {
  bottom: number;
  id: string;
  kind: string;
  points: Point2D[];
  top: number;
};

type ThreeSceneData = {
  bounds: GeometryBounds;
  elements: ThreeElement[];
  floors: ThreeFloor[];
  openings: ThreeOpening[];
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

const ARC_SEGMENT_COUNT = 18;
const CANVAS_LONG_PRESS_MS = 280;
const GEOMETRY_PADDING_RATIO = 0.04;
const PLAN_STAGE_HEIGHT = 880;
const PLAN_STAGE_WIDTH = 704;
const STRUCTURE_STAGE_HEIGHT = 430;
const STRUCTURE_STAGE_WIDTH = 610;
const STRUCTURE_HEIGHT_SCALE = 0.42;
const MIN_CANVAS_SCALE = 0.7;
const MAX_CANVAS_SCALE = 1.8;
const TOUCH_ROTATION_SENSITIVITY = 0.34;
const THREE_TOUCH_PITCH_SENSITIVITY = 0.28;
const THREE_CAMERA_WIDTH = 6.8;
const THREE_CAMERA_HEIGHT = 5.2;
const THREE_FLOOR_THICKNESS = 0.035;
const THREE_WALL_THICKNESS = 0.07;

const ROOM_NAME_OPTIONS = [
  "客餐厅",
  "主卧",
  "次卧",
  "儿童房",
  "厨房",
  "卫生间",
  "阳台",
  "书房",
  "玄关",
  "衣帽间",
  "储物间",
  "其他",
];

function findRoom(rooms: ConfirmRoom[], roomId: string): ConfirmRoom | undefined {
  return rooms.find((room) => room.id === roomId);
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

function toPoint3D(value: unknown): Point3D | null {
  const point = getRecord(value);

  if (!point) {
    return null;
  }

  const x = getNumber(point.x);
  const y = getNumber(point.y);
  const z = getNumber(point.z) ?? 0;
  return x === null || y === null ? null : { x, y, z };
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

function pointsEqual3D(left: Point3D, right: Point3D): boolean {
  return pointsEqual(left, right) && Math.abs(left.z - right.z) < 0.001;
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

  const curveType = getString(curve.tp);
  if (curveType === "ARC2") {
    return toArcPoints(curve);
  }

  const p0 = toPoint(curve.p0);
  const p1 = toPoint(curve.p1);
  return [p0, p1].filter((point): point is Point2D => point !== null);
}

function toCurvePoints3D(curveValue: unknown): Point3D[] {
  const curve = getRecord(curveValue);

  if (!curve) {
    return [];
  }

  const p0 = toPoint3D(curve.p0);
  const p1 = toPoint3D(curve.p1);
  return [p0, p1].filter((point): point is Point3D => point !== null);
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

function buildGeometryBounds3D(pointGroups: Point3D[][]): GeometryBounds3D | null {
  const points = pointGroups.flat();

  if (points.length === 0) {
    return null;
  }

  return {
    maxX: Math.max(...points.map((point) => point.x)),
    maxY: Math.max(...points.map((point) => point.y)),
    maxZ: Math.max(...points.map((point) => point.z)),
    minX: Math.min(...points.map((point) => point.x)),
    minY: Math.min(...points.map((point) => point.y)),
    minZ: Math.min(...points.map((point) => point.z)),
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
  return [
    `transform: scale(${clampCanvasScale(scale).toFixed(2)}) rotate(${normalizeCanvasRotation(rotation)}deg)`,
  ].join("; ");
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

function toStageBoxStyle(
  bounds: GeometryBounds,
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): string {
  const topLeft = toMappedPoint(
    { x: bounds.minX, y: bounds.minY },
    globalBounds,
    stageWidth,
    stageHeight,
  );
  const bottomRight = toMappedPoint(
    { x: bounds.maxX, y: bounds.maxY },
    globalBounds,
    stageWidth,
    stageHeight,
  );
  return [
    `left: ${toRpx(topLeft.x)}`,
    `top: ${toRpx(topLeft.y)}`,
    `width: ${toRpx(bottomRight.x - topLeft.x)}`,
    `height: ${toRpx(bottomRight.y - topLeft.y)}`,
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

function toPolygonStyleText(
  points: Point2D[],
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): string {
  const bounds = toBounds(points);

  if (!bounds) {
    return "";
  }

  return [
    toStageBoxStyle(bounds, globalBounds, stageWidth, stageHeight),
    toPolygonClipText(points, bounds),
  ].filter(Boolean).join("; ");
}

function toStyleText(
  roomBounds: GeometryBounds,
  globalBounds: GeometryBounds,
  stageWidth = STRUCTURE_STAGE_WIDTH,
  stageHeight = STRUCTURE_STAGE_HEIGHT,
): string {
  return toStageBoxStyle(roomBounds, globalBounds, stageWidth, stageHeight);
}

function toLineStyleText(
  p0: Point2D,
  p1: Point2D,
  globalBounds: GeometryBounds,
): string {
  const start = toMappedPoint(p0, globalBounds, PLAN_STAGE_WIDTH, PLAN_STAGE_HEIGHT);
  const end = toMappedPoint(p1, globalBounds, PLAN_STAGE_WIDTH, PLAN_STAGE_HEIGHT);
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

function toClosedSegments(points: Point2D[]): Array<{ p0: Point2D; p1: Point2D }> {
  const segments = toSegments(points);
  const firstPoint = points[0];
  const lastPoint = points[points.length - 1];

  if (firstPoint && lastPoint && !pointsEqual(firstPoint, lastPoint)) {
    segments.push({ p0: lastPoint, p1: firstPoint });
  }

  return segments;
}

function toInterval(record: Record<string, unknown>): { bottom: number; top: number } {
  const interval = getRecord(record.interval);
  const bottom = Math.max(0, getNumber(interval?.s) ?? 0);
  const top = Math.max(bottom, getNumber(interval?.e) ?? 0);
  return { bottom, top };
}

function toPointAtHeight(point: Point2D, z: number): Point3D {
  return { x: point.x, y: point.y, z };
}

function toFaceStyleFromProjectedPoints(points: Point2D[], zIndex: number): string {
  const bounds = toBounds(points);

  if (!bounds) {
    return "";
  }

  return [
    `left: ${toRpx(bounds.minX)}`,
    `top: ${toRpx(bounds.minY)}`,
    `width: ${toRpx(bounds.maxX - bounds.minX)}`,
    `height: ${toRpx(bounds.maxY - bounds.minY)}`,
    toPolygonClipText(points, bounds),
    `z-index: ${zIndex}`,
  ].filter(Boolean).join("; ");
}

function toRawIsoPoint(point: Point3D, bounds: GeometryBounds3D): Point2D {
  const spanX = Math.max(bounds.maxX - bounds.minX, 1);
  const spanY = Math.max(bounds.maxY - bounds.minY, 1);
  const spanZ = Math.max(bounds.maxZ - bounds.minZ, 1);
  const x = (point.x - bounds.minX) / spanX - 0.5;
  const y = (point.y - bounds.minY) / spanY - 0.5;
  const z = (point.z - bounds.minZ) / spanZ;
  return {
    x: (x - y) * 0.76,
    y: (x + y) * 0.36 - z * STRUCTURE_HEIGHT_SCALE,
  };
}

function buildProjectionBounds(points: Point3D[], bounds: GeometryBounds3D): ProjectionBounds {
  const projected = points.map((point) => toRawIsoPoint(point, bounds));
  return {
    maxX: Math.max(...projected.map((point) => point.x)),
    maxY: Math.max(...projected.map((point) => point.y)),
    minX: Math.min(...projected.map((point) => point.x)),
    minY: Math.min(...projected.map((point) => point.y)),
  };
}

function toProjectedPoint(
  point: Point3D,
  geometryBounds: GeometryBounds3D,
  projectionBounds: ProjectionBounds,
): Point2D {
  const rawPoint = toRawIsoPoint(point, geometryBounds);
  const projectionWidth = Math.max(projectionBounds.maxX - projectionBounds.minX, 0.1);
  const projectionHeight = Math.max(projectionBounds.maxY - projectionBounds.minY, 0.1);
  const scale = Math.min(
    (STRUCTURE_STAGE_WIDTH * 0.9) / projectionWidth,
    (STRUCTURE_STAGE_HEIGHT * 0.86) / projectionHeight,
  );
  const offsetX = (STRUCTURE_STAGE_WIDTH - projectionWidth * scale) / 2;
  const offsetY = (STRUCTURE_STAGE_HEIGHT - projectionHeight * scale) / 2;
  return {
    x: offsetX + (rawPoint.x - projectionBounds.minX) * scale,
    y: offsetY + (rawPoint.y - projectionBounds.minY) * scale,
  };
}

function toProjectedStructureFace(
  face: RawStructureFace,
  geometryBounds: GeometryBounds3D,
  projectionBounds: ProjectionBounds,
  index: number,
): StructureFace | null {
  const projectedPoints = face.points.map((point) =>
    toProjectedPoint(point, geometryBounds, projectionBounds)
  );
  const styleText = toFaceStyleFromProjectedPoints(projectedPoints, face.sortOrder + index);

  if (!styleText) {
    return null;
  }

  return {
    areaText: face.areaText ?? "",
    id: face.id,
    kindClass: face.kindClass,
    name: face.name ?? "",
    roomId: face.roomId ?? "",
    styleText,
  };
}

function toRoomFloorFaces(rooms: Record<string, unknown>[]): RawStructureFace[] {
  return rooms
    .map((room, index): RawStructureFace | null => {
      const points = toRoomPoints(room);

      if (points.length < 3) {
        return null;
      }

      const roomId = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type) || "";
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        id: `${roomId}-floor`,
        kindClass: `structure-face-floor room-type-${toClassSuffix(roomType) || "unknown"}`,
        name: getString(room.name) || getString(room.roomName) || "未命名空间",
        points: points.map((point) => toPointAtHeight(point, 0)),
        roomId,
        sortOrder: 10,
      };
    })
    .filter((face): face is RawStructureFace => face !== null);
}

function toWallFaces(walls: Record<string, unknown>[]): RawStructureFace[] {
  const seenLocations = new Set<string>();
  const faces: RawStructureFace[] = [];

  for (const wall of walls) {
    const interval = toInterval(wall);

    if (interval.top <= 0) {
      continue;
    }

    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenLocations.has(locationKey)) {
      continue;
    }
    seenLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${faces.length + 1}`;
    for (const [index, segment] of toSegments(toWallPoints(wall)).entries()) {
      faces.push({
        id: `${wallId}-face-${index}`,
        kindClass: "structure-face-wall",
        points: [
          toPointAtHeight(segment.p0, interval.bottom),
          toPointAtHeight(segment.p1, interval.bottom),
          toPointAtHeight(segment.p1, interval.top),
          toPointAtHeight(segment.p0, interval.top),
        ],
        sortOrder: 70,
      });
    }
  }

  return faces;
}

function toExtrudedElementFaces(elements: Record<string, unknown>[]): RawStructureFace[] {
  const faces: RawStructureFace[] = [];

  for (const element of elements) {
    const kind = getString(element.type) || getString(element.elementType) ||
      getString(element.tp) || "element";
    const kindClass = `structure-face-${toClassSuffix(kind) || "element"}`;
    const elementId = getString(element.elementId) || getString(element.id) ||
      `element-${faces.length + 1}`;
    const points = toStructureElementPoints(element);
    const interval = toInterval(element);

    if (points.length < 3) {
      continue;
    }

    if (kind === "floorHole" || interval.top <= 0) {
      faces.push({
        id: `${elementId}-floor`,
        kindClass,
        points: points.map((point) => toPointAtHeight(point, 8)),
        sortOrder: 95,
      });
      continue;
    }

    faces.push({
      id: `${elementId}-top`,
      kindClass,
      points: points.map((point) => toPointAtHeight(point, interval.top)),
      sortOrder: 130,
    });

    for (const [index, segment] of toClosedSegments(points).entries()) {
      faces.push({
        id: `${elementId}-side-${index}`,
        kindClass,
        points: [
          toPointAtHeight(segment.p0, interval.bottom),
          toPointAtHeight(segment.p1, interval.bottom),
          toPointAtHeight(segment.p1, interval.top),
          toPointAtHeight(segment.p0, interval.top),
        ],
        sortOrder: 105 + index,
      });
    }
  }

  return faces;
}

function toOpeningFaces(openings: Record<string, unknown>[]): RawStructureFace[] {
  return openings
    .map((opening, index): RawStructureFace | null => {
      const points: Point3D[] = [];
      for (const segmentInfo of getRecordList(opening.segmentInfos)) {
        const curve3d = getRecord(segmentInfo.curve3d);
        for (const curveValue of getArray(curve3d?.curves)) {
          for (const point of toCurvePoints3D(curveValue)) {
            const lastPoint = points[points.length - 1];
            if (!lastPoint || !pointsEqual3D(lastPoint, point)) {
              points.push(point);
            }
          }
        }
      }

      if (points.length < 3) {
        return null;
      }

      const kind = getString(opening.type) || getString(opening.tp) || "opening";
      const openingId = getString(opening.holeId) || getString(opening.id) ||
        `opening-${index + 1}`;
      return {
        id: `${openingId}-face`,
        kindClass: `structure-face-opening structure-face-opening-${toClassSuffix(kind)}`,
        points,
        sortOrder: 150 + index,
      };
    })
    .filter((face): face is RawStructureFace => face !== null);
}

function toStructureFaces(
  rooms: Record<string, unknown>[],
  walls: Record<string, unknown>[],
  openings: Record<string, unknown>[],
  elements: Record<string, unknown>[],
): StructureFace[] {
  const rawFaces = [
    ...toRoomFloorFaces(rooms),
    ...toWallFaces(walls),
    ...toExtrudedElementFaces(elements),
    ...toOpeningFaces(openings),
  ];
  const geometryBounds = buildGeometryBounds3D(rawFaces.map((face) => face.points));

  if (!geometryBounds) {
    return [];
  }

  const projectionBounds = buildProjectionBounds(rawFaces.flatMap((face) => face.points), geometryBounds);
  return rawFaces
    .map((face, index) => toProjectedStructureFace(face, geometryBounds, projectionBounds, index))
    .filter((face): face is StructureFace => face !== null);
}

function toWallSegments(
  walls: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): PlanLine[] {
  const seenLocations = new Set<string>();
  const lines: PlanLine[] = [];

  for (const wall of walls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenLocations.has(locationKey)) {
      continue;
    }
    seenLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${lines.length + 1}`;
    const points = toWallPoints(wall);
    for (const [index, segment] of toSegments(points).entries()) {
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

function toOpeningSegments(
  openings: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): PlanLine[] {
  const lines: PlanLine[] = [];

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

function toStructureElements(
  elements: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): PlanElement[] {
  return elements
    .map((element, index): PlanElement | null => {
      const points = toStructureElementPoints(element);
      const styleText = toPolygonStyleText(
        points,
        globalBounds,
        PLAN_STAGE_WIDTH,
        PLAN_STAGE_HEIGHT,
      );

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
    .filter((element): element is PlanElement => element !== null);
}

function toConfirmRooms(
  sourceRooms: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): ConfirmRoom[] {
  return sourceRooms
    .map((room, index): ConfirmRoom | null => {
      const points = toRoomPoints(room);
      const bounds = toBounds(points);

      if (!bounds) {
        return null;
      }

      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type) || "";
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        id,
        name: getString(room.name) || getString(room.roomName) || "未命名空间",
        planStyleText: toPolygonStyleText(
          points,
          globalBounds,
          PLAN_STAGE_WIDTH,
          PLAN_STAGE_HEIGHT,
        ),
        sortOrder: getNumber(room.displayOrder) ?? getNumber(room.display_order) ?? index,
        structureStyleText: toStyleText(
          bounds,
          globalBounds,
          STRUCTURE_STAGE_WIDTH,
          STRUCTURE_STAGE_HEIGHT,
        ),
        typeClass: `room-type-${toClassSuffix(roomType) || "unknown"}`,
      };
    })
    .filter((room): room is ConfirmRoom => room !== null)
    .sort((left, right) => left.sortOrder - right.sortOrder);
}

function toConfirmStructure(structureSnapshot: StructureSnapshot): ConfirmStructure {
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
      openingSegments: [],
      rooms: [],
      structureFaces: [],
      structureElements: [],
      wallSegments: [],
    };
  }

  const expandedBounds = expandBounds(globalBounds);
  return {
    openingSegments: toOpeningSegments(sourceOpenings, expandedBounds),
    rooms: toConfirmRooms(sourceRooms, expandedBounds),
    structureFaces: toStructureFaces(sourceRooms, sourceWalls, sourceOpenings, sourceElements),
    structureElements: toStructureElements(sourceElements, expandedBounds),
    wallSegments: toWallSegments(sourceWalls, expandedBounds),
  };
}

function toThreeSceneData(structureSnapshot: StructureSnapshot): ThreeSceneData | null {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  const sourceWalls = getRecordList(structureSnapshot.walls);
  const sourceOpenings = getRecordList(structureSnapshot.openings);
  const sourceElements = getRecordList(structureSnapshot.element_mesh_summary);
  const bounds = buildGeometryBounds([
    ...sourceRooms.map(toRoomPoints),
    ...sourceWalls.map(toWallPoints),
    ...sourceOpenings.map(toOpeningPoints),
    ...sourceElements.map(toStructureElementPoints),
  ]);

  if (!bounds) {
    return null;
  }

  const floors = sourceRooms
    .map((room, index): ThreeFloor | null => {
      const points = toRoomPoints(room);

      if (points.length < 3) {
        return null;
      }

      const roomId = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        id: `${roomId}-floor`,
        name: getString(room.name) || getString(room.roomName) || "未命名空间",
        points,
        roomId,
      };
    })
    .filter((floor): floor is ThreeFloor => floor !== null);

  const walls: ThreeWall[] = [];
  const seenWallLocations = new Set<string>();
  for (const wall of sourceWalls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenWallLocations.has(locationKey)) {
      continue;
    }
    seenWallLocations.add(locationKey);

    const interval = toInterval(wall);
    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${walls.length + 1}`;
    for (const [index, segment] of toSegments(toWallPoints(wall)).entries()) {
      walls.push({
        bottom: interval.bottom,
        id: `${wallId}-${index}`,
        p0: segment.p0,
        p1: segment.p1,
        top: interval.top,
      });
    }
  }

  const openings: ThreeOpening[] = [];
  for (const opening of sourceOpenings) {
    const openingId = getString(opening.holeId) || getString(opening.id) ||
      `opening-${openings.length + 1}`;
    const kind = getString(opening.type) || getString(opening.tp) || "opening";
    const interval = toInterval(opening);
    for (const [index, segment] of toSegments(toOpeningPoints(opening)).entries()) {
      openings.push({
        bottom: interval.bottom,
        id: `${openingId}-${index}`,
        kind,
        p0: segment.p0,
        p1: segment.p1,
        top: interval.top,
      });
    }
  }

  const elements = sourceElements
    .map((element, index): ThreeElement | null => {
      const points = toStructureElementPoints(element);

      if (points.length < 3) {
        return null;
      }

      const interval = toInterval(element);
      const kind = getString(element.type) || getString(element.elementType) ||
        getString(element.tp) || "element";
      return {
        bottom: interval.bottom,
        id: getString(element.elementId) || getString(element.id) || `element-${index + 1}`,
        kind,
        points,
        top: interval.top,
      };
    })
    .filter((element): element is ThreeElement => element !== null);

  return {
    bounds: expandBounds(bounds),
    elements,
    floors,
    openings,
    walls,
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
  return Math.max(width, height) * 0.28;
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

function toThreeElementBox(points: Point2D[], bounds: GeometryBounds, scale: number): GeometryBounds | null {
  const rawBounds = toBounds(points);

  if (!rawBounds) {
    return null;
  }

  const min = toThreePoint({ x: rawBounds.minX, y: rawBounds.minY }, bounds, scale);
  const max = toThreePoint({ x: rawBounds.maxX, y: rawBounds.maxY }, bounds, scale);
  return {
    maxX: Math.max(min.x, max.x),
    maxY: Math.max(min.z, max.z),
    minX: Math.min(min.x, max.x),
    minY: Math.min(min.z, max.z),
  };
}

Page({
  data: {
    canvasRotation: 0,
    canvasScale: 1,
    canvasTransformStyle: toCanvasTransformStyle(1, 0),
    errorMessage: "",
    loading: false,
    openingSegments: [] as PlanLine[],
    plan: null as FloorPlanSearchResult | null,
    roomNameOptions: ROOM_NAME_OPTIONS,
    rooms: [] as ConfirmRoom[],
    selectedRoomAreaText: "",
    selectedRoomId: "",
    selectedRoomName: "",
    showRoomNamePanel: false,
    structureFaces: [] as StructureFace[],
    structureElements: [] as PlanElement[],
    threeSceneData: null as ThreeSceneData | null,
    threeRotationX: 0,
    threeRotationY: 0,
    viewMode: "2d" as ViewMode,
    wallSegments: [] as PlanLine[],
  },

  gestureState: {
    mode: "idle",
    pinchDistance: 0,
    startPoint: null,
    startRotation: 0,
    startScale: 1,
    startThreeRotationX: 0,
    startThreeRotationY: 0,
  } as GestureState,
  longPressTimer: null as ReturnType<typeof setTimeout> | null,
  suppressNextRoomTap: false,
  threeRuntime: null as ThreeRuntime | null,

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const plan = getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    this.setData({
      canvasRotation: 0,
      canvasScale: 1,
      canvasTransformStyle: toCanvasTransformStyle(1, 0),
      errorMessage: "",
      loading: true,
      openingSegments: [],
      plan,
      rooms: [],
      selectedRoomAreaText: "",
      selectedRoomId: "",
      selectedRoomName: "",
      showRoomNamePanel: false,
      structureFaces: [],
      structureElements: [],
      threeSceneData: null,
      threeRotationX: 0,
      threeRotationY: 0,
      wallSegments: [],
    });

    void this.loadStructure(plan);
  },

  onShow() {
    if (!this.data.plan || this.data.loading) {
      return;
    }

    void this.loadStructure(this.data.plan);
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

    if (!this.data.plan) {
      this.setData({ plan });
    }

    try {
      await this.loadStructure(plan);
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadStructure(plan: FloorPlanSearchResult) {
    this.setData({
      errorMessage: "",
      loading: true,
      openingSegments: [],
      rooms: [],
      selectedRoomAreaText: "",
      selectedRoomId: "",
      selectedRoomName: "",
      showRoomNamePanel: false,
      structureFaces: [],
      structureElements: [],
      threeSceneData: null,
      wallSegments: [],
    });

    try {
      const snapshots = await createFloorplanSnapshot(plan.plan_id, {
        city: plan.city,
        community_name: plan.community_name,
        name: plan.name,
        area_square_meters: plan.area_square_meters,
        room_summary: plan.room_summary,
        thumbnail_url: plan.thumbnail_url,
        community_id: plan.community_id,
        province: plan.province,
      });
      const confirmStructure = toConfirmStructure(snapshots.structure_snapshot);
      const threeSceneData = toThreeSceneData(snapshots.structure_snapshot);

      if (confirmStructure.rooms.length === 0) {
        this.setData({
          errorMessage: "后端未返回可确认的空间数据",
          loading: false,
          openingSegments: [],
          rooms: [],
          structureFaces: [],
          structureElements: [],
          threeSceneData: null,
          wallSegments: [],
        });
        return;
      }

      this.setData({
        errorMessage: "",
        loading: false,
        openingSegments: confirmStructure.openingSegments,
        rooms: confirmStructure.rooms,
        structureFaces: confirmStructure.structureFaces,
        structureElements: confirmStructure.structureElements,
        threeSceneData,
        wallSegments: confirmStructure.wallSegments,
      });
      this.renderThreeStructure();
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型结构加载失败"),
        loading: false,
        openingSegments: [],
        rooms: [],
        structureFaces: [],
        structureElements: [],
        threeSceneData: null,
        wallSegments: [],
      });
    }
  },

  handleSwitchMode(event: WechatMiniprogram.TouchEvent) {
    const viewMode = String(event.currentTarget.dataset.mode ?? "");

    if (viewMode !== "2d" && viewMode !== "3d") {
      return;
    }

    this.setData({ viewMode });

    if (viewMode === "3d") {
      this.renderThreeStructure();
      return;
    }

    this.threeRuntime = null;
  },

  updateCanvasTransform(scale: number, rotation: number) {
    const canvasScale = clampCanvasScale(scale);
    const canvasRotation = normalizeCanvasRotation(rotation);

    this.setData({
      canvasRotation,
      canvasScale,
      canvasTransformStyle: toCanvasTransformStyle(canvasScale, canvasRotation),
    });

    if (this.data.viewMode === "3d") {
      this.updateThreeViewport(canvasScale, this.data.threeRotationX, this.data.threeRotationY);
    }
  },

  clearLongPressTimer() {
    if (this.longPressTimer !== null) {
      clearTimeout(this.longPressTimer);
      this.longPressTimer = null;
    }
  },

  handleViewportTouchStart(event: WechatMiniprogram.TouchEvent) {
    const touches = event.touches;
    this.clearLongPressTimer();

    if (touches.length >= 2) {
      this.startPinchZoom(touches);
      return;
    }

    if (touches.length !== 1) {
      return;
    }

    this.gestureState = {
      mode: "pending-rotation",
      pinchDistance: 0,
      startPoint: getTouchPoint(touches[0]),
      startRotation: this.data.canvasRotation,
      startScale: this.data.canvasScale,
      startThreeRotationX: this.data.threeRotationX,
      startThreeRotationY: this.data.threeRotationY,
    };
    this.longPressTimer = setTimeout(() => {
      this.startSingleFingerRotation();
    }, CANVAS_LONG_PRESS_MS);
  },

  handleViewportTouchMove(event: WechatMiniprogram.TouchEvent) {
    const touches = event.touches;

    if (touches.length >= 2) {
      if (this.gestureState.mode !== "pinching") {
        this.startPinchZoom(touches);
      }
      this.updatePinchZoom(touches);
      return;
    }

    if (touches.length !== 1 || this.gestureState.mode !== "rotating" || !this.gestureState.startPoint) {
      return;
    }

    const currentPoint = getTouchPoint(touches[0]);
    const deltaX = currentPoint.x - this.gestureState.startPoint.x;
    const deltaY = currentPoint.y - this.gestureState.startPoint.y;

    if (this.data.viewMode === "3d") {
      this.updateThreeRotation(
        this.gestureState.startThreeRotationX + deltaY * THREE_TOUCH_PITCH_SENSITIVITY,
        this.gestureState.startThreeRotationY + deltaX * TOUCH_ROTATION_SENSITIVITY,
      );
      return;
    }

    this.updateCanvasTransform(
      this.gestureState.startScale,
      this.gestureState.startRotation + deltaX * TOUCH_ROTATION_SENSITIVITY,
    );
  },

  handleViewportTouchEnd() {
    const shouldSuppressTap =
      this.gestureState.mode === "rotating" || this.gestureState.mode === "pinching";

    this.clearLongPressTimer();
    this.gestureState = {
      mode: "idle",
      pinchDistance: 0,
      startPoint: null,
      startRotation: this.data.canvasRotation,
      startScale: this.data.canvasScale,
      startThreeRotationX: this.data.threeRotationX,
      startThreeRotationY: this.data.threeRotationY,
    };
    this.suppressNextRoomTap = shouldSuppressTap;
  },

  startSingleFingerRotation() {
    if (this.gestureState.mode !== "pending-rotation") {
      return;
    }

    this.gestureState = {
      ...this.gestureState,
      mode: "rotating",
      startRotation: this.data.canvasRotation,
      startScale: this.data.canvasScale,
      startThreeRotationX: this.data.threeRotationX,
      startThreeRotationY: this.data.threeRotationY,
    };
    this.suppressNextRoomTap = true;
  },

  startPinchZoom(touches: WechatMiniprogram.TouchDetail[]) {
    const firstTouch = touches[0];
    const secondTouch = touches[1];

    if (!firstTouch || !secondTouch) {
      return;
    }

    this.clearLongPressTimer();
    this.gestureState = {
      mode: "pinching",
      pinchDistance: getTouchDistance(getTouchPoint(firstTouch), getTouchPoint(secondTouch)),
      startPoint: null,
      startRotation: this.data.canvasRotation,
      startScale: this.data.canvasScale,
      startThreeRotationX: this.data.threeRotationX,
      startThreeRotationY: this.data.threeRotationY,
    };
    this.suppressNextRoomTap = true;
  },

  updatePinchZoom(touches: WechatMiniprogram.TouchDetail[]) {
    const firstTouch = touches[0];
    const secondTouch = touches[1];

    if (!firstTouch || !secondTouch || this.gestureState.mode !== "pinching") {
      return;
    }

    const distance = getTouchDistance(getTouchPoint(firstTouch), getTouchPoint(secondTouch));

    if (this.gestureState.pinchDistance <= 0) {
      return;
    }

    this.updateCanvasTransform(
      this.gestureState.startScale * (distance / this.gestureState.pinchDistance),
      this.gestureState.startRotation,
    );
  },

  updateThreeRotation(rotationX: number, rotationY: number) {
    const threeRotationX = normalizeCanvasRotation(rotationX);
    const threeRotationY = normalizeCanvasRotation(rotationY);

    this.setData({
      threeRotationX,
      threeRotationY,
    });
    this.updateThreeViewport(this.data.canvasScale, threeRotationX, threeRotationY);
  },

  updateThreeViewport(scale: number, rotationX: number, rotationY: number) {
    if (!this.threeRuntime) {
      this.renderThreeStructure();
      return;
    }

    this.threeRuntime.camera.zoom = scale;
    this.threeRuntime.camera.updateProjectionMatrix();
    this.threeRuntime.modelGroup.rotation.set(
      (rotationX * Math.PI) / 180,
      (rotationY * Math.PI) / 180,
      0,
    );
    this.threeRuntime.renderer.render(this.threeRuntime.scene, this.threeRuntime.camera);
  },

  renderThreeStructure() {
    if (this.data.viewMode !== "3d" || !this.data.threeSceneData) {
      return;
    }

    wx.nextTick(() => {
      wx.createSelectorQuery()
        .select("#structure-webgl")
        .fields({ node: true, size: true })
        .exec((results) => {
          const result = results[0] as { height?: number; node?: { height: number; width: number }; width?: number } | undefined;
          const canvas = result?.node;

          if (!canvas || !this.data.threeSceneData) {
            return;
          }

          const pixelRatio = wx.getSystemInfoSync().pixelRatio;
          const canvasWidth = Math.max(1, Math.round(result?.width ?? STRUCTURE_STAGE_WIDTH));
          const canvasHeight = Math.max(1, Math.round(result?.height ?? STRUCTURE_STAGE_HEIGHT));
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
          const light = new THREE.DirectionalLight(0xffffff, 0.9);
          light.position.set(3.8, 7.4, 4.6);
          scene.add(light);

          const sceneData = this.data.threeSceneData;
          const modelGroup = new THREE.Group();
          const worldScale = getThreeWorldScale(sceneData.bounds);
          const defaultTop = getThreeDefaultTop(sceneData.bounds);
          const floorMaterial = new THREE.MeshLambertMaterial({
            color: 0xfffbf2,
            side: THREE.DoubleSide,
          });
          const wallMaterial = new THREE.MeshLambertMaterial({ color: 0x58605a });
          const edgeMaterial = new THREE.LineBasicMaterial({ color: 0x323833 });
          const doorMaterial = new THREE.MeshLambertMaterial({ color: 0xe6aa58 });
          const windowMaterial = new THREE.MeshLambertMaterial({ color: 0x75bde8 });
          const elementMaterial = new THREE.MeshLambertMaterial({ color: 0x7f8980 });
          const beamMaterial = new THREE.MeshLambertMaterial({ color: 0xd8923f });
          const floorHoleMaterial = new THREE.MeshBasicMaterial({
            color: 0xffffff,
            opacity: 0.54,
            transparent: true,
          });

          const addEdges = (geometry: InstanceType<typeof THREE.BoxGeometry>, target: InstanceType<typeof THREE.Mesh>) => {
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

          const addSegmentBox = (
            segment: ThreeWall,
            material: unknown,
            thickness: number,
            fallbackTop: number,
          ) => {
            const start = toThreePoint(segment.p0, sceneData.bounds, worldScale);
            const end = toThreePoint(segment.p1, sceneData.bounds, worldScale);
            const deltaX = end.x - start.x;
            const deltaZ = end.z - start.z;
            const length = Math.max(Math.sqrt(deltaX * deltaX + deltaZ * deltaZ), 0.02);
            const rawTop = segment.top > segment.bottom ? segment.top : fallbackTop;
            const bottom = toThreeHeight(segment.bottom, worldScale);
            const height = Math.max(toThreeHeight(rawTop - segment.bottom, worldScale), 0.08);
            const geometry = new THREE.BoxGeometry(length, height, thickness);
            const mesh = new THREE.Mesh(geometry, material);
            mesh.position.set((start.x + end.x) / 2, bottom + height / 2, (start.z + end.z) / 2);
            mesh.rotation.set(0, -Math.atan2(deltaZ, deltaX), 0);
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
            const floorMesh = new THREE.Mesh(geometry, floorMaterial);
            floorMesh.rotation.set(-Math.PI / 2, 0, 0);
            floorMesh.position.set(0, THREE_FLOOR_THICKNESS, 0);
            floorMesh.userData = { roomId: floor.roomId };
            modelGroup.add(floorMesh);
          }

          for (const wall of sceneData.walls) {
            addSegmentBox(wall, wallMaterial, THREE_WALL_THICKNESS, defaultTop);
          }

          for (const opening of sceneData.openings) {
            addSegmentBox(
              opening,
              opening.kind === "window" ? windowMaterial : doorMaterial,
              THREE_WALL_THICKNESS * 1.4,
              defaultTop * 0.78,
            );
          }

          for (const element of sceneData.elements) {
            const box = toThreeElementBox(element.points, sceneData.bounds, worldScale);

            if (!box) {
              continue;
            }

            const width = Math.max(box.maxX - box.minX, 0.06);
            const depth = Math.max(box.maxY - box.minY, 0.06);
            const isFloorHole = element.kind === "floorHole";
            const rawTop = element.top > element.bottom ? element.top : defaultTop;
            const height = isFloorHole
              ? THREE_FLOOR_THICKNESS
              : Math.max(toThreeHeight(rawTop - element.bottom, worldScale), 0.12);
            const geometry = new THREE.BoxGeometry(width, height, depth);
            const material = isFloorHole
              ? floorHoleMaterial
              : element.kind === "beam"
                ? beamMaterial
                : elementMaterial;
            const mesh = new THREE.Mesh(geometry, material);
            const bottom = isFloorHole ? THREE_FLOOR_THICKNESS * 1.6 : toThreeHeight(element.bottom, worldScale);
            mesh.position.set((box.minX + box.maxX) / 2, bottom + height / 2, (box.minY + box.maxY) / 2);
            modelGroup.add(mesh);
            addEdges(geometry, mesh);
          }

          modelGroup.rotation.set(
            (this.data.threeRotationX * Math.PI) / 180,
            (this.data.threeRotationY * Math.PI) / 180,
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

  handleSelectRoom(event: WechatMiniprogram.TouchEvent) {
    if (this.suppressNextRoomTap) {
      this.suppressNextRoomTap = false;
      return;
    }

    const selectedRoomId = String(event.currentTarget.dataset.roomId ?? "");
    const selectedRoom = findRoom(this.data.rooms, selectedRoomId);

    if (!selectedRoom) {
      return;
    }

    this.setData({
      selectedRoomAreaText: selectedRoom.areaText,
      selectedRoomId,
      selectedRoomName: selectedRoom.name,
      showRoomNamePanel: true,
    });
  },

  handleSelectRoomName(event: WechatMiniprogram.TouchEvent) {
    const name = String(event.currentTarget.dataset.name ?? "");
    const selectedRoomId = this.data.selectedRoomId;

    if (!name || !selectedRoomId) {
      return;
    }

    const rooms = this.data.rooms.map((room) =>
      room.id === selectedRoomId ? { ...room, name } : room,
    );

    this.setData({
      rooms,
      selectedRoomName: name,
    });
  },

  handleCloseRoomNamePanel() {
    this.setData({ showRoomNamePanel: false });
  },

  handleBack() {
    if (getCurrentPages().length > 1) {
      wx.navigateBack();
      return;
    }

    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleConfirm() {
    if (!this.data.plan || this.data.rooms.length === 0) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    saveSelectedRoomNameOverrides(
      this.data.rooms.map((room) => ({
        name: room.name,
        room_id: room.id,
      })),
    );
    wx.navigateTo({ url: "/pages/style-select/index" });
  },
});
