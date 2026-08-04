import type { StructureLayout, StructureSnapshot } from "../../services/api";
import { FURNITURE_ICONS, FURNITURE_PHOTOS } from "./furniture-icons";
import type { GeometryBounds, Point2D, Segment2D } from "./geometry";
import {
  buildGeometryBounds,
  expandBounds,
  pointInPolygon,
  polygonArea,
  toBounds,
  toSegments,
} from "./geometry";
import {
  getNumber,
  getRecord,
  getRecordList,
  getString,
  toOpeningHostIds,
  toOpeningKind as toCanonicalOpeningKind,
  toOpeningPoints,
  toRoomPoints,
  toStructureElementPoints,
  toWallPoints,
} from "./parse";
import {
  DEFAULT_WALL_THICKNESS_MM,
  resolveWallThicknessMm,
} from "./wall-thickness";

export type ConfirmRoom = {
  id: string;
  name: string;
  areaText: string;
  hueClass: string;
  labelClass: string;
  labelStyleText: string;
  materialSrc: string;
  planStyleText: string;
  sortOrder: number;
  typeClass: string;
};

export type PlanLine = {
  hitStyleText: string;
  id: string;
  kindClass: string;
  styleText: string;
  wallId: string;
  worldPerStage: number;
};

export type PlanOpening = {
  id: string;
  kind: "door" | "slide" | "window" | "bay" | "pass";
  kindClass: string;
  gapStyleText: string;
  styleText: string;
};

export type PlanElement = {
  id: string;
  kindClass: string;
  styleText: string;
};

// 尺寸标注(聚焦单空间时):房间外侧的宽/深尺寸线
export type PlanDimension = {
  id: string;
  kind: "h" | "v";
  labelStyleText: string;
  labelText: string;
  styleText: string;
};

export type ConfirmStructure = {
  dimensions: PlanDimension[];
  openingSegments: PlanOpening[];
  rooms: ConfirmRoom[];
  structureElements: PlanElement[];
  wallSegments: PlanLine[];
};

export const PLAN_STAGE_HEIGHT = 880;
export const PLAN_STAGE_WIDTH = 704;

const MIN_WALL_STAGE_THICKNESS = 5;
const MIN_WALL_HIT_STAGE_THICKNESS = 28;
const MIN_OPENING_STAGE_THICKNESS = 8;
const MIN_OPENING_SPAN_MM = 80;
const DISPLAY_PRIMARY_WALL_THICKNESS_MM = 240;
const DISPLAY_INTERIOR_WALL_THICKNESS_MM = 120;
// 酷家乐 doorType=4 为推拉/宽洞门;普通平开门的跨度可能包含门框/宽洞,
// 不再仅按跨度推断对开双扇,避免普通门被重复绘制。
const SLIDE_DOOR_TYPE = 4;
// 酷家乐 windowType=2 为飘窗;窗记录只有墙面立面轮廓(平面投影为直线),
// 凸出台的平面几何数据里没有,按行业符号以固定深度向户外侧画凸台。
// 观感对齐数据自带凸台墙的飘窗(120 厚细墙框 + 外缘窗,实测台深 579~670mm)
const BAY_WINDOW_TYPE = 2;
const BAY_WINDOW_DEPTH_MM = 600;

// 等比舞台映射:两轴共用同一 scale(取 min),内容在舞台内居中,保证户型不变形。
// 酷家乐 mesh 世界坐标 y 轴向北(数学坐标系),屏幕 y 向下,这里翻转 y 使北朝上,
// 与酷家乐官方户型缩略图(plan-search 页)朝向一致
type StageMapper = {
  offsetX: number;
  offsetY: number;
  scale: number;
};

function createStageMapper(
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): StageMapper {
  const globalWidth = Math.max(globalBounds.maxX - globalBounds.minX, 1);
  const globalHeight = Math.max(globalBounds.maxY - globalBounds.minY, 1);
  const scale = Math.min(stageWidth / globalWidth, stageHeight / globalHeight);
  return {
    offsetX: (stageWidth - globalWidth * scale) / 2 - globalBounds.minX * scale,
    offsetY: (stageHeight - globalHeight * scale) / 2 + globalBounds.maxY * scale,
    scale,
  };
}

function toStagePoint(point: Point2D, mapper: StageMapper): Point2D {
  return {
    x: point.x * mapper.scale + mapper.offsetX,
    y: mapper.offsetY - point.y * mapper.scale,
  };
}

export function findRoom(rooms: ConfirmRoom[], roomId: string): ConfirmRoom | undefined {
  return rooms.find((room) => room.id === roomId);
}

export function toClassSuffix(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-zA-Z0-9-]/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

export function formatAreaText(area: number | null): string {
  return area === null ? "" : `${area.toFixed(2)}㎡`;
}

function toPercent(value: number): string {
  return `${Math.max(0, Math.min(100, value)).toFixed(3)}%`;
}

function toRpx(value: number): string {
  return `${value.toFixed(2)}rpx`;
}

// 多边形定位盒 + clip-path:先整体映射到屏幕坐标再归一化,y 翻转天然自洽
function toPolygonStyleText(points: Point2D[], mapper: StageMapper): string {
  const mapped = points.map((point) => toStagePoint(point, mapper));
  const bounds = toBounds(mapped);

  if (!bounds) {
    return "";
  }

  const width = bounds.maxX - bounds.minX;
  const height = bounds.maxY - bounds.minY;
  const boxStyle = [
    `left: ${toRpx(bounds.minX)}`,
    `top: ${toRpx(bounds.minY)}`,
    `width: ${toRpx(width)}`,
    `height: ${toRpx(height)}`,
  ].join("; ");

  if (mapped.length < 3 || width <= 0 || height <= 0) {
    return boxStyle;
  }

  const polygon = mapped
    .map((point) => {
      const x = ((point.x - bounds.minX) / width) * 100;
      const y = ((point.y - bounds.minY) / height) * 100;
      return `${toPercent(x)} ${toPercent(y)}`;
    })
    .join(", ");
  return `${boxStyle}; clip-path: polygon(${polygon}); -webkit-clip-path: polygon(${polygon})`;
}

// 带厚度的线段盒:origin 在左边中点,两端各延伸半厚,让墙体转角处相互咬合成实心
function toThickLineStyleText(
  p0: Point2D,
  p1: Point2D,
  mapper: StageMapper,
  thickness: number,
): string {
  const start = toStagePoint(p0, mapper);
  const end = toStagePoint(p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 0.5) {
    return "";
  }

  const half = thickness / 2;
  const dirX = deltaX / length;
  const dirY = deltaY / length;
  return [
    `left: ${toRpx(start.x - dirX * half)}`,
    `top: ${toRpx(start.y - dirY * half - half)}`,
    `width: ${toRpx(length + thickness)}`,
    `height: ${toRpx(thickness)}`,
    `transform: rotate(${(Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3)}deg)`,
  ].join("; ");
}

function toWallId(wall: Record<string, unknown>): string {
  return getString(wall.wallId) || getString(wall.id);
}

function toWallSegmentById(walls: Record<string, unknown>[]): Map<string, Segment2D> {
  const segmentById = new Map<string, Segment2D>();

  for (const wall of walls) {
    const id = toWallId(wall);
    if (!id) {
      continue;
    }
    const segment = toSegments(toWallPoints(wall))[0];
    if (segment) {
      segmentById.set(id, segment);
    }
  }

  return segmentById;
}

// 空调机位围墙:一侧在 AC 空间内、另一侧不属于任何室内房间(即隔开机位与户外),
// 机位整体不入图,这些围墙一并隐藏;AC 与室内之间的主墙不受影响
function isAcEnclosureWall(
  segment: Segment2D,
  thicknessStage: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
  acShapes: RoomShape[],
): boolean {
  if (acShapes.length === 0) {
    return false;
  }

  const start = toStagePoint(segment.p0, mapper);
  const end = toStagePoint(segment.p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return false;
  }

  const probe = thicknessStage / 2 + 6;
  const perpX = (-deltaY / length) * probe;
  const perpY = (deltaX / length) * probe;
  const midX = (start.x + end.x) / 2;
  const midY = (start.y + end.y) / 2;
  const plus = { x: midX + perpX, y: midY + perpY };
  const minus = { x: midX - perpX, y: midY - perpY };
  const plusInAc = doorSideScore(plus, acShapes) > 0;
  const minusInAc = doorSideScore(minus, acShapes) > 0;
  const plusInRoom = doorSideScore(plus, roomShapes) > 0;
  const minusInRoom = doorSideScore(minus, roomShapes) > 0;
  return (plusInAc && !minusInRoom) || (minusInAc && !plusInRoom);
}

// 户外构造细墙(飘窗台/空调位围墙):细墙且两侧均不落在任何房间内。
// 制图上按窗台细线淡化,不画成承重墙的重黑
const OUTDOOR_THIN_WALL_MAX_MM = 130;

function isOutdoorThinWall(
  segment: Segment2D,
  thicknessMm: number,
  thicknessStage: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
): boolean {
  if (thicknessMm > OUTDOOR_THIN_WALL_MAX_MM) {
    return false;
  }

  const start = toStagePoint(segment.p0, mapper);
  const end = toStagePoint(segment.p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return false;
  }

  const probe = thicknessStage / 2 + 6;
  const perpX = (-deltaY / length) * probe;
  const perpY = (deltaX / length) * probe;
  const midX = (start.x + end.x) / 2;
  const midY = (start.y + end.y) / 2;
  return (
    doorSideScore({ x: midX + perpX, y: midY + perpY }, roomShapes) <= 0 &&
    doorSideScore({ x: midX - perpX, y: midY - perpY }, roomShapes) <= 0
  );
}

function wallRoomSideCount(
  segment: Segment2D,
  thicknessStage: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
): number {
  const start = toStagePoint(segment.p0, mapper);
  const end = toStagePoint(segment.p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return 0;
  }

  const probe = thicknessStage / 2 + 6;
  const perpX = (-deltaY / length) * probe;
  const perpY = (deltaX / length) * probe;
  const midX = (start.x + end.x) / 2;
  const midY = (start.y + end.y) / 2;
  return Number(
    doorSideScore({ x: midX + perpX, y: midY + perpY }, roomShapes) > 0,
  ) + Number(
    doorSideScore({ x: midX - perpX, y: midY - perpY }, roomShapes) > 0,
  );
}

function isBearingWall(wall: Record<string, unknown>): boolean {
  return wall.bearing === true || getString(wall.bearing).toLowerCase() === "true";
}

type WallPresentation = {
  kindClass: string;
  thicknessMm: number;
};

function toWallPresentation(
  wall: Record<string, unknown>,
  segment: Segment2D,
  mapper: StageMapper,
  roomShapes: RoomShape[],
): WallPresentation {
  const sourceThicknessMm = resolveWallThicknessMm(wall.thickness);
  const sourceThicknessStage = Math.max(
    sourceThicknessMm * mapper.scale,
    MIN_WALL_STAGE_THICKNESS,
  );
  if (
    isOutdoorThinWall(
      segment,
      sourceThicknessMm,
      sourceThicknessStage,
      mapper,
      roomShapes,
    )
  ) {
    return {
      kindClass: "wall-line-solid wall-line-outdoor",
      thicknessMm: sourceThicknessMm,
    };
  }

  const sideCount = wallRoomSideCount(
    segment,
    sourceThicknessStage,
    mapper,
    roomShapes,
  );
  const bearing = isBearingWall(wall);
  const classes = [
    "wall-line-solid",
    sideCount === 1
      ? "wall-line-exterior"
      : sideCount >= 2
        ? "wall-line-interior"
        : "wall-line-unclassified",
  ];
  if (bearing) {
    classes.push("wall-line-bearing");
  }
  return {
    kindClass: classes.join(" "),
    thicknessMm:
      bearing || sideCount === 1
        ? DISPLAY_PRIMARY_WALL_THICKNESS_MM
        : sideCount >= 2
          ? DISPLAY_INTERIOR_WALL_THICKNESS_MM
          : sourceThicknessMm,
  };
}

function toWallDisplayThicknessById(
  walls: Record<string, unknown>[],
  mapper: StageMapper,
  roomShapes: RoomShape[],
): Map<string, number> {
  const thicknessById = new Map<string, number>();

  for (const wall of walls) {
    const id = toWallId(wall);
    const segment = toSegments(toWallPoints(wall))[0];
    if (id && segment) {
      thicknessById.set(
        id,
        toWallPresentation(wall, segment, mapper, roomShapes).thicknessMm,
      );
    }
  }

  return thicknessById;
}

function toWallSegments(
  walls: Record<string, unknown>[],
  mapper: StageMapper,
  roomShapes: RoomShape[],
  acShapes: RoomShape[],
  focusShape: RoomShape | null,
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
    const sourceThicknessMm = resolveWallThicknessMm(wall.thickness);
    const sourceThickness = Math.max(
      sourceThicknessMm * mapper.scale,
      MIN_WALL_STAGE_THICKNESS,
    );
    const points = toWallPoints(wall);
    for (const [index, segment] of toSegments(points).entries()) {
      if (isAcEnclosureWall(segment, sourceThickness, mapper, roomShapes, acShapes)) {
        continue;
      }
      const presentation = toWallPresentation(wall, segment, mapper, roomShapes);
      const displayThickness = Math.max(
        presentation.thicknessMm * mapper.scale,
        MIN_WALL_STAGE_THICKNESS,
      );
      // 聚焦单空间:只保留贴着该空间的墙
      if (
        focusShape &&
        !spanTouchesShapes(
          toStagePoint(segment.p0, mapper),
          toStagePoint(segment.p1, mapper),
          sourceThickness / 2 + 6,
          [focusShape],
        )
      ) {
        continue;
      }

      const styleText = toThickLineStyleText(
        segment.p0,
        segment.p1,
        mapper,
        displayThickness,
      );
      if (styleText) {
        lines.push({
          hitStyleText: toThickLineStyleText(
            segment.p0,
            segment.p1,
            mapper,
            Math.max(displayThickness, MIN_WALL_HIT_STAGE_THICKNESS),
          ),
          id: `${wallId}-${index}`,
          kindClass: presentation.kindClass,
          styleText,
          wallId,
          worldPerStage: 1 / mapper.scale,
        });
      }
    }
  }

  return lines;
}

// 开口的平面跨度:segmentInfos 曲线含垂直段投影后的重复点,取两两距离最远的点对作为门/窗洞口线段。
// 部分酷家乐洞口轮廓会返回“穿墙深度线”而非沿墙门宽;有宿主墙时按墙方向重建,避免门符号横穿墙体。
export function toOpeningSpan(
  points: Point2D[],
  hostWall?: Segment2D,
): Segment2D | null {
  let best: Segment2D | null = null;
  let bestDistance = 0;

  for (let i = 0; i < points.length; i += 1) {
    for (let j = i + 1; j < points.length; j += 1) {
      const deltaX = points[j].x - points[i].x;
      const deltaY = points[j].y - points[i].y;
      const distance = deltaX * deltaX + deltaY * deltaY;
      if (distance > bestDistance) {
        bestDistance = distance;
        best = { p0: points[i], p1: points[j] };
      }
    }
  }

  if (!best || bestDistance < MIN_OPENING_SPAN_MM * MIN_OPENING_SPAN_MM) {
    return null;
  }

  if (!hostWall) {
    return best;
  }

  const wallDeltaX = hostWall.p1.x - hostWall.p0.x;
  const wallDeltaY = hostWall.p1.y - hostWall.p0.y;
  const wallLength = Math.sqrt(wallDeltaX * wallDeltaX + wallDeltaY * wallDeltaY);
  const spanDeltaX = best.p1.x - best.p0.x;
  const spanDeltaY = best.p1.y - best.p0.y;
  const spanLength = Math.sqrt(spanDeltaX * spanDeltaX + spanDeltaY * spanDeltaY);

  if (wallLength < 1 || spanLength < 1) {
    return best;
  }

  const alignment = Math.abs(
    (wallDeltaX * spanDeltaX + wallDeltaY * spanDeltaY) / (wallLength * spanLength),
  );
  // 同向时保留供应商端点顺序(openSide 依赖端点顺序);仅修正明显垂直的洞口线。
  if (alignment >= 0.7) {
    return best;
  }

  const midX = (best.p0.x + best.p1.x) / 2;
  const midY = (best.p0.y + best.p1.y) / 2;
  const dirX = wallDeltaX / wallLength;
  const dirY = wallDeltaY / wallLength;
  return {
    p0: { x: midX - dirX * spanLength / 2, y: midY - dirY * spanLength / 2 },
    p1: { x: midX + dirX * spanLength / 2, y: midY + dirY * spanLength / 2 },
  };
}

function toOpeningKind(opening: Record<string, unknown>): "door" | "window" | "pass" {
  const kind = toCanonicalOpeningKind(opening);
  if (kind === "door") {
    return "door";
  }
  if (kind === "window") {
    return "window";
  }
  return "pass";
}

function toOpeningHostThickness(
  opening: Record<string, unknown>,
  thicknessById: Map<string, number>,
): number {
  const hostId = toOpeningHostIds(opening)[0];
  return thicknessById.get(hostId) ?? DEFAULT_WALL_THICKNESS_MM;
}

type RoomRole = "interior" | "balcony" | "bathroom" | "outdoor";

// 空间形状缓存:用于判断开门弧应朝向哪一侧。多边形预映射到屏幕坐标,
// 与门符号渲染同坐标系,翻转/缩放下判定与视觉永远一致
type RoomShape = {
  area: number;
  centroid: Point2D;
  points: Point2D[];
  role: RoomRole;
  segments: Segment2D[];
};

// 空调机位:数据中以 room 存在(name 为 "AC"/含"空调"),是户外构造而非室内空间
export function isAcRoomName(name: string): boolean {
  return /^ac$/i.test(name.trim()) || name.includes("空调");
}

function toShape(
  points: Point2D[],
  mapper: StageMapper,
  role: RoomRole = "interior",
): RoomShape {
  const mapped = points.map((point) => toStagePoint(point, mapper));
  const centroid = mapped.reduce(
    (sum, point) => ({ x: sum.x + point.x, y: sum.y + point.y }),
    { x: 0, y: 0 },
  );
  if (mapped.length > 0) {
    centroid.x /= mapped.length;
    centroid.y /= mapped.length;
  }
  return {
    area: Math.abs(polygonArea(mapped)),
    centroid,
    points: mapped,
    role,
    segments: toSegments(mapped),
  };
}

function roomName(room: Record<string, unknown>): string {
  return getString(room.name) ||
    getString(room.roomName) ||
    getString(room.roomType) ||
    getString(room.room_type);
}

function roomRole(name: string): RoomRole {
  if (/阳台|balcony|terrace/i.test(name)) {
    return "balcony";
  }
  if (/卫|浴|洗手|bath|toilet|washroom|lavatory/i.test(name)) {
    return "bathroom";
  }
  return "interior";
}

// 室内空间(门弧朝向/户外墙判定用),空调机位不参与
function toRoomShapes(
  sourceRooms: Record<string, unknown>[],
  mapper: StageMapper,
): RoomShape[] {
  return sourceRooms
    .filter((room) => !isAcRoomName(roomName(room)))
    .map((room) => ({ points: toRoomPoints(room), role: roomRole(roomName(room)) }))
    .filter(({ points }) => points.length >= 3)
    .map(({ points, role }) => toShape(points, mapper, role));
}

function toAcShapes(
  sourceRooms: Record<string, unknown>[],
  mapper: StageMapper,
): RoomShape[] {
  return sourceRooms
    .filter((room) => isAcRoomName(roomName(room)))
    .map(toRoomPoints)
    .filter((points) => points.length >= 3)
    .map((points) => toShape(points, mapper, "outdoor"));
}

// 洞口线段任一侧的采样点是否落入给定形状(识别挂在空调机位上的格栅口)
function spanTouchesShapes(
  start: Point2D,
  end: Point2D,
  probeOffset: number,
  shapes: RoomShape[],
): boolean {
  if (shapes.length === 0) {
    return false;
  }

  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return false;
  }

  const perpX = (-deltaY / length) * probeOffset;
  const perpY = (deltaX / length) * probeOffset;
  const midX = (start.x + end.x) / 2;
  const midY = (start.y + end.y) / 2;
  return (
    doorSideScore({ x: midX + perpX, y: midY + perpY }, shapes) > 0 ||
    doorSideScore({ x: midX - perpX, y: midY - perpY }, shapes) > 0
  );
}

function doorSideScore(point: Point2D, roomShapes: RoomShape[]): number {
  let best = 0;

  for (const shape of roomShapes) {
    if (shape.area > best && pointInPolygon(point, shape.points)) {
      best = shape.area;
    }
  }

  return best;
}

type RoomSideInfo = {
  area: number;
  role: RoomRole;
  shape: RoomShape;
};

function roomRolePriority(role: RoomRole): number {
  if (role === "bathroom") {
    return 3;
  }
  if (role === "interior") {
    return 2;
  }
  if (role === "balcony") {
    return 1;
  }
  return 0;
}

function selectRoomSideShape(shapes: RoomShape[]): RoomSideInfo | null {
  if (shapes.length === 0) {
    return null;
  }
  const selected = [...shapes].sort((left, right) =>
    roomRolePriority(right.role) - roomRolePriority(left.role) || right.area - left.area,
  )[0];
  return { area: selected.area, role: selected.role, shape: selected };
}

// 门洞两侧的空间归属:优先在靠墙位置采样,失败时使用房间重心兜底。
function roomSideInfoAtDistances(
  center: Point2D,
  normal: Point2D,
  width: number,
  sign: number,
  wallThickness: number,
  roomShapes: RoomShape[],
): RoomSideInfo | null {
  const nearWall = Math.max(wallThickness + 2, 6);
  const distances = [
    nearWall,
    Math.max(nearWall + 4, width * 0.35),
    Math.max(nearWall + 8, width * 0.75),
    Math.max(nearWall + 16, width * 1.5),
  ];
  for (const distance of distances) {
    const point = {
      x: center.x + normal.x * distance * sign,
      y: center.y + normal.y * distance * sign,
    };
    const containingShapes = roomShapes.filter((shape) => pointInPolygon(point, shape.points));
    const selected = selectRoomSideShape(containingShapes);
    if (selected) {
      return selected;
    }
  }

  return selectRoomSideShape(
    roomShapes.filter((shape) => {
      const side =
        (shape.centroid.x - center.x) * normal.x * sign +
        (shape.centroid.y - center.y) * normal.y * sign;
      return side > 0;
    }),
  );
}

type DoorArcDecision = {
  flip: boolean;
  roomShape: RoomShape | null;
};

function resolveDoorArc(
  hinge: Point2D,
  target: Point2D,
  wallThickness: number,
  roomShapes: RoomShape[],
): DoorArcDecision {
  const deltaX = target.x - hinge.x;
  const deltaY = target.y - hinge.y;
  const width = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (width < 1) {
    return { flip: false, roomShape: null };
  }

  const dirX = deltaX / width;
  const dirY = deltaY / width;
  const center = {
    x: hinge.x + dirX * width * 0.5,
    y: hinge.y + dirY * width * 0.5,
  };
  const normal = { x: -dirY, y: dirX };
  // CSS 的未翻转弧线位于门洞方向的 normal 正侧;采样应从洞口中点
  // 向两边推进,而不是从铰链沿弧线半径取一个可能落在墙里的点。
  const plusSide = roomSideInfoAtDistances(center, normal, width, 1, wallThickness, roomShapes);
  const minusSide = roomSideInfoAtDistances(center, normal, width, -1, wallThickness, roomShapes);

  if (!minusSide) {
    return { flip: false, roomShape: plusSide?.shape ?? null };
  }
  if (!plusSide) {
    return { flip: true, roomShape: minusSide.shape };
  }

  // 阳台门和卫生间门都优先向所属空间内部开启，再选择靠墙的合页端。
  if (plusSide.role === "balcony" && minusSide.role !== "balcony") {
    return { flip: false, roomShape: plusSide.shape };
  }
  if (minusSide.role === "balcony" && plusSide.role !== "balcony") {
    return { flip: true, roomShape: minusSide.shape };
  }
  if (plusSide.role === "bathroom" && minusSide.role !== "bathroom") {
    return { flip: false, roomShape: plusSide.shape };
  }
  if (minusSide.role === "bathroom" && plusSide.role !== "bathroom") {
    return { flip: true, roomShape: minusSide.shape };
  }
  return minusSide.area < plusSide.area
    ? { flip: true, roomShape: minusSide.shape }
    : { flip: false, roomShape: plusSide.shape };
}

function pointToSegmentDistance(point: Point2D, segment: Segment2D): number {
  const deltaX = segment.p1.x - segment.p0.x;
  const deltaY = segment.p1.y - segment.p0.y;
  const lengthSquared = deltaX * deltaX + deltaY * deltaY;
  if (lengthSquared < 1) {
    const dx = point.x - segment.p0.x;
    const dy = point.y - segment.p0.y;
    return Math.sqrt(dx * dx + dy * dy);
  }

  const projection = Math.max(
    0,
    Math.min(
      1,
      ((point.x - segment.p0.x) * deltaX +
        (point.y - segment.p0.y) * deltaY) /
        lengthSquared,
    ),
  );
  const closest = {
    x: segment.p0.x + deltaX * projection,
    y: segment.p0.y + deltaY * projection,
  };
  const dx = point.x - closest.x;
  const dy = point.y - closest.y;
  return Math.sqrt(dx * dx + dy * dy);
}

type DoorWallSwing = {
  distance: number;
  flip: boolean;
};

// 优先让合页和门扇朝靠近的垂直墙体侧布置(常规“门扇贴墙”规则)。
// 返回 null 表示两侧都没有找到可信的邻墙，调用方再回退到房间几何推断。
function findDoorWallSwing(
  hinge: Point2D,
  target: Point2D,
  wallThickness: number,
  mapper: StageMapper,
  otherWallSegments: Segment2D[],
  roomShapes: RoomShape[],
  preferredFlip?: boolean,
  preferredRoomShape?: RoomShape | null,
): DoorWallSwing | null {
  const deltaX = target.x - hinge.x;
  const deltaY = target.y - hinge.y;
  const width = Math.sqrt(deltaX * deltaX + deltaY * deltaY);
  if (width < 1) {
    return null;
  }

  const doorDirection = { x: deltaX / width, y: deltaY / width };
  const wallProbeStart = Math.max(wallThickness * 0.65, 4);
  const wallProbeEnd = width + Math.max(wallThickness, 8);
  const sampleFractions = [0.32, 0.56, 0.8, 1];
  // 户型缩放后邻墙与门扇的像素间距可能接近半个门宽，不能只用墙厚作为阈值。
  const maxClearance = Math.max(wallThickness * 3, width * 0.75, 24);
  // 特殊空间(卫生间/阳台)只在所属空间轮廓内找贴墙合页,避免被客厅/走廊
  // 的轮廓线抢走候选端点。没有明确所属空间时再回退到全量墙体。
  const roomWallSegments = preferredRoomShape
    ? preferredRoomShape.segments
    : roomShapes.flatMap((shape) => shape.segments);
  const wallSegments = preferredRoomShape
    ? roomWallSegments
    : [
        ...otherWallSegments.map((sourceWall) => ({
          p0: toStagePoint(sourceWall.p0, mapper),
          p1: toStagePoint(sourceWall.p1, mapper),
        })),
        ...roomWallSegments,
      ];
  if (wallSegments.length === 0) {
    return null;
  }

  function nearestWallDistance(sign: number): number | null {
    const leafDirection = {
      x: -doorDirection.y * sign,
      y: doorDirection.x * sign,
    };
    const samples = sampleFractions.map((fraction) => ({
      x: hinge.x + leafDirection.x * width * fraction,
      y: hinge.y + leafDirection.y * width * fraction,
    }));
    let nearest = Number.POSITIVE_INFINITY;

    for (const wall of wallSegments) {
      const wallDeltaX = wall.p1.x - wall.p0.x;
      const wallDeltaY = wall.p1.y - wall.p0.y;
      const wallLength = Math.sqrt(wallDeltaX * wallDeltaX + wallDeltaY * wallDeltaY);
      if (wallLength < 1) {
        continue;
      }

      // 邻墙应与门扇方向基本平行；否则只是远处的普通墙线，不应改变开门侧。
      const alignment = Math.abs(
        (wallDeltaX * leafDirection.x + wallDeltaY * leafDirection.y) / wallLength,
      );
      if (alignment < 0.7) {
        continue;
      }

      const projections = [wall.p0, wall.p1].map(
        (point) =>
          (point.x - hinge.x) * leafDirection.x +
          (point.y - hinge.y) * leafDirection.y,
      );
      const minProjection = Math.min(...projections);
      const maxProjection = Math.max(...projections);
      if (
        maxProjection < wallProbeStart - maxClearance ||
        minProjection > wallProbeEnd + maxClearance
      ) {
        continue;
      }

      const distance = Math.min(
        ...samples.map((sample) => pointToSegmentDistance(sample, wall)),
      );
      if (distance <= maxClearance) {
        nearest = Math.min(nearest, distance);
      }
    }

    return Number.isFinite(nearest) ? nearest : null;
  }

  const plusDistance = nearestWallDistance(1);
  const minusDistance = nearestWallDistance(-1);
  if (plusDistance === null && minusDistance === null) {
    return null;
  }
  if (preferredFlip !== undefined) {
    const preferredDistance = preferredFlip ? minusDistance : plusDistance;
    return preferredDistance === null
      ? null
      : { distance: preferredDistance, flip: preferredFlip };
  }
  if (plusDistance === null) {
    return { distance: minusDistance as number, flip: true };
  }
  if (minusDistance === null) {
    return { distance: plusDistance, flip: false };
  }
  return {
    distance: Math.min(plusDistance, minusDistance),
    flip: minusDistance < plusDistance,
  };
}

// 门符号:容器为门宽见方的正方形,origin 固定在铰链角;门扇沿容器左边,弧连接扇末端与墙洞另一端
function toDoorSymbol(
  id: string,
  span: Segment2D,
  openSide: string,
  wallThickness: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
  otherWallSegments: Segment2D[],
): PlanOpening | null {
  const normalizedOpenSide = openSide.trim().toLowerCase();
  const hasProviderHinge = normalizedOpenSide === "left" || normalizedOpenSide === "right";
  const providerHingeFirst = normalizedOpenSide !== "right";
  let hingeFirst = providerHingeFirst;
  let wallSwing: DoorWallSwing | null = null;

  // 两个门框端点都尝试一次，选择“室内侧 + 靠墙”的组合。
  // provider 端点只作为平局时的优先项，避免默认 openSide 把合页固定到错误一端。
  const candidateHingeOrder = hasProviderHinge
    ? [providerHingeFirst, !providerHingeFirst]
    : [true, false];
  for (const candidateHingeFirst of candidateHingeOrder) {
    const candidateHinge = toStagePoint(
      candidateHingeFirst ? span.p0 : span.p1,
      mapper,
    );
    const candidateTarget = toStagePoint(
      candidateHingeFirst ? span.p1 : span.p0,
      mapper,
    );
    const candidateArc = resolveDoorArc(
      candidateHinge,
      candidateTarget,
      wallThickness,
      roomShapes,
    );
    const candidateSwing = findDoorWallSwing(
      candidateHinge,
      candidateTarget,
      wallThickness,
      mapper,
      otherWallSegments,
      roomShapes,
      candidateArc.flip,
      candidateArc.roomShape?.role === "balcony" || candidateArc.roomShape?.role === "bathroom"
        ? candidateArc.roomShape
        : null,
    );
    if (candidateSwing && (!wallSwing || candidateSwing.distance < wallSwing.distance)) {
      hingeFirst = candidateHingeFirst;
      wallSwing = candidateSwing;
    }
  }

  const hinge = toStagePoint(hingeFirst ? span.p0 : span.p1, mapper);
  const target = toStagePoint(hingeFirst ? span.p1 : span.p0, mapper);
  const deltaX = target.x - hinge.x;
  const deltaY = target.y - hinge.y;
  const width = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (width < 1) {
    return null;
  }

  const inwardArc = resolveDoorArc(hinge, target, wallThickness, roomShapes);
  const inwardFlip = inwardArc.flip;
  // openSide 仅作为供应商端点的平局提示,不等价于门弧的内外开方向。
  // 门弧必须先落在室内侧，再在该侧优先贴墙，避免翻到走廊或户外。
  const wallSideSwing = wallSwing ?? findDoorWallSwing(
    hinge,
    target,
    wallThickness,
    mapper,
    otherWallSegments,
    roomShapes,
    inwardFlip,
    inwardArc.roomShape?.role === "balcony" || inwardArc.roomShape?.role === "bathroom"
      ? inwardArc.roomShape
      : null,
  );
  const flip = wallSideSwing?.flip ?? inwardFlip;
  const normal = { x: -deltaY / width, y: deltaX / width };
  // 供应商门洞通常落在墙体中心线;门扇铰链应落在开启侧的墙内边缘,
  // 否则门叶和弧线会有一半嵌在墙厚里。翻转时开启侧为 normal 负侧。
  const arcSide = flip ? -1 : 1;
  const hingeInset = wallThickness / 2;
  const anchor = {
    x: hinge.x + normal.x * hingeInset * arcSide,
    y: hinge.y + normal.y * hingeInset * arcSide,
  };
  const rotation = (Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3);
  const gapThickness = Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS);
  return {
    gapStyleText: [
      `top: ${toRpx(-gapThickness)}`,
      `height: ${toRpx(gapThickness)}`,
    ].join("; "),
    id,
    kind: "door",
    kindClass: "opening-type-door",
    styleText: [
      `left: ${toRpx(anchor.x)}`,
      `top: ${toRpx(anchor.y)}`,
      `width: ${toRpx(width)}`,
      `height: ${toRpx(width)}`,
      `transform: rotate(${rotation}deg)${flip ? " scaleY(-1)" : ""}`,
    ].join("; "),
  };
}

// 推拉门符号:洞口白底 + 两条错位的门扇线(各占一半略带搭接)
function toSlideSymbol(
  id: string,
  span: Segment2D,
  wallThickness: number,
  mapper: StageMapper,
): PlanOpening | null {
  const start = toStagePoint(span.p0, mapper);
  const end = toStagePoint(span.p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return null;
  }

  const thickness = Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS) + 4;
  return {
    gapStyleText: "",
    id,
    kind: "slide",
    kindClass: "opening-type-slide",
    styleText: [
      `left: ${toRpx(start.x)}`,
      `top: ${toRpx(start.y - thickness / 2)}`,
      `width: ${toRpx(length)}`,
      `height: ${toRpx(thickness)}`,
      `transform: rotate(${(Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3)}deg)`,
    ].join("; "),
  };
}

// 飘窗凸出方向:朝户外侧(采样点不落在任何房间的一侧);两侧同为室内/户外时保持默认
function shouldFlipBayOutward(
  start: Point2D,
  end: Point2D,
  probeOffset: number,
  roomShapes: RoomShape[],
): boolean {
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return false;
  }

  const perpX = (-deltaY / length) * probeOffset;
  const perpY = (deltaX / length) * probeOffset;
  const midX = (start.x + end.x) / 2;
  const midY = (start.y + end.y) / 2;
  const plusScore = doorSideScore({ x: midX + perpX, y: midY + perpY }, roomShapes);
  const minusScore = doorSideScore({ x: midX - perpX, y: midY - perpY }, roomShapes);
  return plusScore > 0 && minusScore <= 0;
}

// 飘窗符号:洞口留白 + 向户外凸出的窗台(白底描边)+ 外缘窗线
function toBayWindowSymbol(
  id: string,
  span: Segment2D,
  wallThickness: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
): PlanOpening | null {
  const start = toStagePoint(span.p0, mapper);
  const end = toStagePoint(span.p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return null;
  }

  const gapThickness = Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS);
  const depth = BAY_WINDOW_DEPTH_MM * mapper.scale + gapThickness / 2;
  const flip = shouldFlipBayOutward(start, end, depth, roomShapes);
  const rotation = (Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3);
  return {
    gapStyleText: [
      `top: ${toRpx(-gapThickness / 2)}`,
      `height: ${toRpx(gapThickness)}`,
    ].join("; "),
    id,
    kind: "bay",
    kindClass: "opening-type-bay",
    styleText: [
      `left: ${toRpx(start.x)}`,
      `top: ${toRpx(start.y)}`,
      `width: ${toRpx(length)}`,
      `height: ${toRpx(depth)}`,
      `transform: rotate(${rotation}deg)${flip ? " scaleY(-1)" : ""}`,
    ].join("; "),
  };
}

// 窗/垭口符号:沿墙洞线段的白底条,窗带上下边框与中线(三线窗),垭口为纯留白
function toSpanSymbol(
  id: string,
  kind: "window" | "pass",
  span: Segment2D,
  wallThickness: number,
  mapper: StageMapper,
): PlanOpening | null {
  const start = toStagePoint(span.p0, mapper);
  const end = toStagePoint(span.p1, mapper);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return null;
  }

  const thickness = Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS) +
    (kind === "window" ? 4 : 0);
  return {
    gapStyleText: "",
    id,
    kind,
    kindClass: `opening-type-${kind}`,
    styleText: [
      `left: ${toRpx(start.x)}`,
      `top: ${toRpx(start.y - thickness / 2)}`,
      `width: ${toRpx(length)}`,
      `height: ${toRpx(thickness)}`,
      `transform: rotate(${(Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3)}deg)`,
    ].join("; "),
  };
}

// 门按类型分流:推拉/宽洞门画错位扇线,其余统一画单扇弧;
// 门洞宽度不再作为双扇门的推断依据,因为供应商跨度可能包含门框。
function toDoorSymbols(
  id: string,
  opening: Record<string, unknown>,
  span: Segment2D,
  wallThickness: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
  otherWallSegments: Segment2D[],
): (PlanOpening | null)[] {
  if (getNumber(opening.doorType) === SLIDE_DOOR_TYPE) {
    return [toSlideSymbol(id, span, wallThickness, mapper)];
  }

  const openSide = getString(getRecordList(opening.segmentInfos)[0]?.openSide);
  const spanWidth = Math.sqrt(
    (span.p1.x - span.p0.x) ** 2 + (span.p1.y - span.p0.y) ** 2,
  );

  if (spanWidth * mapper.scale <= 1) {
    return [];
  }
  return [
    toDoorSymbol(
      id,
      span,
      openSide,
      wallThickness,
      mapper,
      roomShapes,
      otherWallSegments,
    ),
  ];
}

function toOpeningSegments(
  openings: Record<string, unknown>[],
  mapper: StageMapper,
  thicknessById: Map<string, number>,
  wallSegmentById: Map<string, Segment2D>,
  roomShapes: RoomShape[],
  acShapes: RoomShape[],
  focusShape: RoomShape | null,
): PlanOpening[] {
  const symbols: PlanOpening[] = [];

  for (const opening of openings) {
    const hostId = toOpeningHostIds(opening)[0];
    const span = toOpeningSpan(toOpeningPoints(opening), wallSegmentById.get(hostId));

    if (!span) {
      continue;
    }

    const id = getString(opening.holeId) || getString(opening.id) ||
      `opening-${symbols.length + 1}`;
    const kind = toOpeningKind(opening);
    const wallThickness =
      toOpeningHostThickness(opening, thicknessById) * mapper.scale;
    // 空调机位上的格栅口不入图(机位整体不显示)
    if (kind === "window" && isAcOpening(span, wallThickness, mapper, acShapes)) {
      continue;
    }
    // 聚焦单空间:只保留该空间边界上的门窗
    if (
      focusShape &&
      !spanTouchesShapes(
        toStagePoint(span.p0, mapper),
        toStagePoint(span.p1, mapper),
        Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS) / 2 + 6,
        [focusShape],
      )
    ) {
      continue;
    }

    let candidates: (PlanOpening | null)[];
    if (kind === "door") {
      const otherWallSegments = [...wallSegmentById.entries()]
        .filter(([wallId]) => wallId !== hostId)
        .map(([, wallSegment]) => wallSegment);
      candidates = toDoorSymbols(
        id,
        opening,
        span,
        wallThickness,
        mapper,
        roomShapes,
        otherWallSegments,
      );
    } else if (kind === "window" && getNumber(opening.windowType) === BAY_WINDOW_TYPE) {
      candidates = [toBayWindowSymbol(id, span, wallThickness, mapper, roomShapes)];
    } else {
      candidates = [toSpanSymbol(id, kind, span, wallThickness, mapper)];
    }

    for (const symbol of candidates) {
      if (symbol) {
        symbols.push(symbol);
      }
    }
  }

  return symbols;
}

// 开口是否属于空调机位(采样点落入 AC 空间)
function isAcOpening(
  span: Segment2D,
  wallThickness: number,
  mapper: StageMapper,
  acShapes: RoomShape[],
): boolean {
  const probe = Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS) / 2 + 6;
  return spanTouchesShapes(
    toStagePoint(span.p0, mapper),
    toStagePoint(span.p1, mapper),
    probe,
    acShapes,
  );
}

function toStructureElements(
  elements: Record<string, unknown>[],
  mapper: StageMapper,
  focusShape: RoomShape | null,
): PlanElement[] {
  return elements
    .map((element, index): PlanElement | null => {
      const points = toStructureElementPoints(element);
      const styleText = toPolygonStyleText(points, mapper);

      if (!styleText) {
        return null;
      }

      // 聚焦单空间:只保留中心落在该空间内的结构件
      if (focusShape && points.length >= 3) {
        const mapped = points.map((point) => toStagePoint(point, mapper));
        const center = mapped.reduce(
          (acc, point) => ({
            x: acc.x + point.x / mapped.length,
            y: acc.y + point.y / mapped.length,
          }),
          { x: 0, y: 0 },
        );
        if (!pointInPolygon(center, focusShape.points)) {
          return null;
        }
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

// 标签按房间在舞台上的实际尺寸分级:小空间收敛为小字名称,放不下就整体隐藏
function toRoomLabelClass(bounds: GeometryBounds, mapper: StageMapper): string {
  const width = (bounds.maxX - bounds.minX) * mapper.scale;
  const height = (bounds.maxY - bounds.minY) * mapper.scale;

  if (width < 60 || height < 48) {
    return "room-tag-hidden";
  }
  if (width < 90 || height < 88) {
    return "room-tag-compact";
  }
  return "";
}

// 面积加权质心(shoelace);退化多边形回退为顶点均值
function polygonCentroid(points: Point2D[]): Point2D {
  const area = polygonArea(points);

  if (Math.abs(area) < 1e-6) {
    const sum = points.reduce((acc, point) => ({ x: acc.x + point.x, y: acc.y + point.y }), {
      x: 0,
      y: 0,
    });
    return { x: sum.x / points.length, y: sum.y / points.length };
  }

  let cx = 0;
  let cy = 0;
  for (let index = 0; index < points.length; index += 1) {
    const current = points[index];
    const next = points[(index + 1) % points.length];
    const factor = current.x * next.y - next.x * current.y;
    cx += (current.x + next.x) * factor;
    cy += (current.y + next.y) * factor;
  }

  return { x: cx / (6 * area), y: cy / (6 * area) };
}

// 浮动标签锚点:优先多边形质心;凹形(L形等)质心可能落在多边形外,
// 依次回退包围盒中心、距质心最近顶点,保证标签落在房间内
function toRoomLabelAnchor(points: Point2D[], mapper: StageMapper): Point2D {
  const centroid = polygonCentroid(points);

  if (pointInPolygon(centroid, points)) {
    return toStagePoint(centroid, mapper);
  }

  const bounds = toBounds(points);

  if (bounds) {
    const center = { x: (bounds.minX + bounds.maxX) / 2, y: (bounds.minY + bounds.maxY) / 2 };

    if (pointInPolygon(center, points)) {
      return toStagePoint(center, mapper);
    }
  }

  const nearest = points.reduce((best, point) => {
    const bestDist = (best.x - centroid.x) ** 2 + (best.y - centroid.y) ** 2;
    const dist = (point.x - centroid.x) ** 2 + (point.y - centroid.y) ** 2;
    return dist < bestDist ? point : best;
  }, points[0]);
  return toStagePoint(nearest, mapper);
}

function toRoomLabelStyleText(points: Point2D[], mapper: StageMapper): string {
  const anchor = toRoomLabelAnchor(points, mapper);
  return [`left: ${toRpx(anchor.x)}`, `top: ${toRpx(anchor.y)}`].join("; ");
}

// 按空间名称归类底色(roomType 在不同数据源间不稳定,名称是用户可见口径)
function toRoomHueClass(name: string): string {
  if (/卧|儿童|榻榻米/.test(name)) {
    return "room-hue-bedroom";
  }
  if (/卫|浴|洗手/.test(name)) {
    return "room-hue-bath";
  }
  if (/厨/.test(name)) {
    return "room-hue-kitchen";
  }
  if (/阳台/.test(name)) {
    return "room-hue-balcony";
  }
  if (/书|办公/.test(name)) {
    return "room-hue-study";
  }
  if (/客|餐|厅/.test(name)) {
    return "room-hue-living";
  }
  return "room-hue-default";
}

function toConfirmRooms(
  sourceRooms: Record<string, unknown>[],
  mapper: StageMapper,
  focusRoomId?: string,
): ConfirmRoom[] {
  return sourceRooms
    .filter((room) => !isAcRoomName(roomName(room)))
    .map((room, index): ConfirmRoom | null => {
      const points = toRoomPoints(room);
      const bounds = toBounds(points);

      if (!bounds) {
        return null;
      }

      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type) || "";
      const rawName = getString(room.name) || getString(room.roomName);
      const name = !rawName || rawName.toLowerCase() === "unknown" ? "未命名空间" : rawName;
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        hueClass: toRoomHueClass(name),
        id,
        labelClass: toRoomLabelClass(bounds, mapper),
        labelStyleText: toRoomLabelStyleText(points, mapper),
        materialSrc: "",
        name,
        planStyleText: toPolygonStyleText(points, mapper),
        sortOrder: getNumber(room.displayOrder) ?? getNumber(room.display_order) ?? index,
        typeClass: `room-type-${toClassSuffix(roomType) || "unknown"}`,
      };
    })
    .filter((room): room is ConfirmRoom => room !== null)
    .filter((room) => !focusRoomId || room.id === focusRoomId)
    .sort((left, right) => left.sortOrder - right.sortOrder);
}

// 聚焦单空间时的视野外扩:容纳墙厚、飘窗凸台与门弧符号
const FOCUS_PADDING_MM = 1000;

function findRoomPoints(
  sourceRooms: Record<string, unknown>[],
  roomId: string,
): Point2D[] | null {
  for (const [index, room] of sourceRooms.entries()) {
    const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
    if (id === roomId) {
      const points = toRoomPoints(room);
      return points.length >= 3 ? points : null;
    }
  }
  return null;
}

// 快照映射:2D 结构层与家具叠加层共用,保证坐标系完全一致;
// focusRoomId 存在且命中时,视野收拢到该空间(单空间放大查看)
function buildSnapshotMapper(
  structureSnapshot: StructureSnapshot,
  focusRoomId?: string,
): StageMapper | null {
  if (focusRoomId) {
    const focusPoints = findRoomPoints(getRecordList(structureSnapshot.rooms), focusRoomId);
    const focusBounds = focusPoints ? toBounds(focusPoints) : null;
    if (focusBounds) {
      return createStageMapper(
        {
          maxX: focusBounds.maxX + FOCUS_PADDING_MM,
          maxY: focusBounds.maxY + FOCUS_PADDING_MM,
          minX: focusBounds.minX - FOCUS_PADDING_MM,
          minY: focusBounds.minY - FOCUS_PADDING_MM,
        },
        PLAN_STAGE_WIDTH,
        PLAN_STAGE_HEIGHT,
      );
    }
  }

  const globalBounds = buildGeometryBounds([
    ...getRecordList(structureSnapshot.rooms).map(toRoomPoints),
    ...getRecordList(structureSnapshot.walls).map(toWallPoints),
    ...getRecordList(structureSnapshot.openings).map(toOpeningPoints),
    ...getRecordList(structureSnapshot.element_mesh_summary).map(toStructureElementPoints),
  ]);

  if (!globalBounds) {
    return null;
  }

  return createStageMapper(expandBounds(globalBounds), PLAN_STAGE_WIDTH, PLAN_STAGE_HEIGHT);
}

// 聚焦空间的宽/深尺寸线:标在房间外侧(上方标宽、左侧标深),单位米
function toFocusDimensions(
  focusPoints: Point2D[],
  mapper: StageMapper,
): PlanDimension[] {
  const worldBounds = toBounds(focusPoints);

  if (!worldBounds) {
    return [];
  }

  const mapped = focusPoints.map((point) => toStagePoint(point, mapper));
  const bounds = toBounds(mapped);

  if (!bounds) {
    return [];
  }

  const widthMeters = (worldBounds.maxX - worldBounds.minX) / 1000;
  const depthMeters = (worldBounds.maxY - worldBounds.minY) / 1000;
  const offset = 34;
  return [
    {
      id: "dim-width",
      kind: "h",
      labelStyleText: [
        `left: ${toRpx((bounds.minX + bounds.maxX) / 2)}`,
        `top: ${toRpx(bounds.minY - offset)}`,
      ].join("; "),
      labelText: `${widthMeters.toFixed(2)}m`,
      styleText: [
        `left: ${toRpx(bounds.minX)}`,
        `top: ${toRpx(bounds.minY - offset)}`,
        `width: ${toRpx(bounds.maxX - bounds.minX)}`,
      ].join("; "),
    },
    {
      id: "dim-depth",
      kind: "v",
      labelStyleText: [
        `left: ${toRpx(bounds.minX - offset)}`,
        `top: ${toRpx((bounds.minY + bounds.maxY) / 2)}`,
      ].join("; "),
      labelText: `${depthMeters.toFixed(2)}m`,
      styleText: [
        `left: ${toRpx(bounds.minX - offset)}`,
        `top: ${toRpx(bounds.minY)}`,
        `height: ${toRpx(bounds.maxY - bounds.minY)}`,
      ].join("; "),
    },
  ];
}

// focusRoomId:聚焦单空间视图——只渲染该空间及其边界构件,视野收拢到该空间
export function toConfirmStructure(
  structureSnapshot: StructureSnapshot,
  focusRoomId?: string,
): ConfirmStructure {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  const sourceWalls = getRecordList(structureSnapshot.walls);
  const sourceOpenings = getRecordList(structureSnapshot.openings);
  const sourceElements = getRecordList(structureSnapshot.element_mesh_summary);
  const mapper = buildSnapshotMapper(structureSnapshot, focusRoomId);

  if (!mapper) {
    return {
      dimensions: [],
      openingSegments: [],
      rooms: [],
      structureElements: [],
      wallSegments: [],
    };
  }

  const wallSegmentById = toWallSegmentById(sourceWalls);
  const roomShapes = toRoomShapes(sourceRooms, mapper);
  const acShapes = toAcShapes(sourceRooms, mapper);
  const thicknessById = toWallDisplayThicknessById(sourceWalls, mapper, roomShapes);
  const focusPoints = focusRoomId ? findRoomPoints(sourceRooms, focusRoomId) : null;
  const focusShape = focusPoints ? toShape(focusPoints, mapper) : null;
  return {
    dimensions: focusPoints ? toFocusDimensions(focusPoints, mapper) : [],
    openingSegments: toOpeningSegments(
      sourceOpenings,
      mapper,
      thicknessById,
      wallSegmentById,
      roomShapes,
      acShapes,
      focusShape,
    ),
    rooms: toConfirmRooms(sourceRooms, mapper, focusRoomId),
    structureElements: toStructureElements(sourceElements, mapper, focusShape),
    wallSegments: toWallSegments(sourceWalls, mapper, roomShapes, acShapes, focusShape),
  };
}

// 家具叠加层(布局预览/编辑):x/y 为房间局部中心(相对 origin_world),
// orientation 为世界系正面法向(0=+x);屏幕 y 翻转后世界角 θ 对应屏幕角 -θ,
// 图标正面朝屏幕 +y(下),故 rotate(-θ-90)。与 furniture-edit 的约定一致
export type PlanFurniture = {
  assetClass: "furniture-photo" | "furniture-vector";
  fallbackIcon: string; // 远程贴图加载失败时回退的本地 SVG
  id: string;
  icon: string;
  invalid: boolean;
  name: string;
  styleText: string;
};

// 舞台比例(rpx/mm):家具拖拽时把舞台位移换算回世界毫米
export function getSnapshotStageScale(
  structureSnapshot: StructureSnapshot,
  focusRoomId?: string,
): number | null {
  return buildSnapshotMapper(structureSnapshot, focusRoomId)?.scale ?? null;
}

export function toFurnitureOverlay(
  structureSnapshot: StructureSnapshot,
  layout: StructureLayout,
  invalidIds?: readonly string[],
  focusRoomId?: string,
): PlanFurniture[] {
  const mapper = buildSnapshotMapper(structureSnapshot, focusRoomId);

  if (!mapper) {
    return [];
  }

  const invalidSet = new Set(invalidIds ?? []);
  const items: PlanFurniture[] = [];
  for (const room of layout.rooms) {
    // 空调机位不入图(与结构层一致),其布局项一并跳过
    if (isAcRoomName(room.room_label)) {
      continue;
    }
    // 聚焦单空间:只渲染该空间的家具
    if (focusRoomId && room.room_id !== focusRoomId) {
      continue;
    }
    for (const item of room.items) {
      const center = toStagePoint(
        {
          x: room.origin_world_x + item.x_mm,
          y: room.origin_world_y + item.y_mm,
        },
        mapper,
      );
      const width = item.width_mm * mapper.scale;
      const depth = item.depth_mm * mapper.scale;

      if (width < 2 || depth < 2) {
        continue;
      }

      const id = `${room.room_id}-${item.slot_id}`;
      const svgIcon = FURNITURE_ICONS[item.name] ?? "";
      const photoIcon = FURNITURE_PHOTOS[item.name];
      items.push({
        assetClass: photoIcon ? "furniture-photo" : "furniture-vector",
        fallbackIcon: svgIcon,
        icon: photoIcon ?? svgIcon,
        id,
        invalid: invalidSet.has(id),
        name: item.name,
        styleText: [
          `left: ${toRpx(center.x - width / 2)}`,
          `top: ${toRpx(center.y - depth / 2)}`,
          `width: ${toRpx(width)}`,
          `height: ${toRpx(depth)}`,
          `transform: rotate(${(-item.orientation_deg - 90).toFixed(1)}deg)`,
        ].join("; "),
      });
    }
  }
  return items;
}
