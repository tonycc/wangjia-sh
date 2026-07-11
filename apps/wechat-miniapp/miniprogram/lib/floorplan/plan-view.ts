import type { StructureSnapshot } from "../../services/api";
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
  getArray,
  getNumber,
  getRecord,
  getRecordList,
  getString,
  toOpeningPoints,
  toRoomPoints,
  toStructureElementPoints,
  toWallPoints,
} from "./parse";

export type ConfirmRoom = {
  id: string;
  name: string;
  areaText: string;
  hueClass: string;
  labelClass: string;
  planStyleText: string;
  sortOrder: number;
  typeClass: string;
};

export type PlanLine = {
  id: string;
  kindClass: string;
  styleText: string;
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

export type ConfirmStructure = {
  openingSegments: PlanOpening[];
  rooms: ConfirmRoom[];
  structureElements: PlanElement[];
  wallSegments: PlanLine[];
};

export const PLAN_STAGE_HEIGHT = 880;
export const PLAN_STAGE_WIDTH = 704;

// 后端 mesh 坐标单位为毫米;墙厚缺失时按国内常见 240 墙兜底
const DEFAULT_WALL_THICKNESS_MM = 240;
const MIN_WALL_STAGE_THICKNESS = 5;
const MIN_OPENING_STAGE_THICKNESS = 8;
const MIN_OPENING_SPAN_MM = 80;
// 酷家乐 doorType=4 为推拉/宽洞门(观测值均 ≥1.5m);平开门超过该宽度按对开双扇画
const SLIDE_DOOR_TYPE = 4;
const DOUBLE_DOOR_MIN_SPAN_MM = 1300;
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

function toWallThicknessById(walls: Record<string, unknown>[]): Map<string, number> {
  const thicknessById = new Map<string, number>();

  for (const wall of walls) {
    const id = getString(wall.wallId) || getString(wall.id);
    const thickness = getNumber(wall.thickness);
    if (id && thickness !== null && thickness > 0) {
      thicknessById.set(id, thickness);
    }
  }

  return thicknessById;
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

function toWallSegments(
  walls: Record<string, unknown>[],
  mapper: StageMapper,
  roomShapes: RoomShape[],
  acShapes: RoomShape[],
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
    const thicknessMm = getNumber(wall.thickness) ?? DEFAULT_WALL_THICKNESS_MM;
    const thickness = Math.max(thicknessMm * mapper.scale, MIN_WALL_STAGE_THICKNESS);
    const points = toWallPoints(wall);
    for (const [index, segment] of toSegments(points).entries()) {
      if (isAcEnclosureWall(segment, thickness, mapper, roomShapes, acShapes)) {
        continue;
      }

      const styleText = toThickLineStyleText(segment.p0, segment.p1, mapper, thickness);
      if (styleText) {
        const outdoor = isOutdoorThinWall(
          segment,
          thicknessMm,
          thickness,
          mapper,
          roomShapes,
        );
        lines.push({
          id: `${wallId}-${index}`,
          kindClass: outdoor ? "wall-line-outdoor" : "wall-line-solid",
          styleText,
        });
      }
    }
  }

  return lines;
}

// 开口的平面跨度:segmentInfos 曲线含垂直段投影后的重复点,取两两距离最远的点对作为门/窗洞口线段
function toOpeningSpan(points: Point2D[]): Segment2D | null {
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

  return bestDistance >= MIN_OPENING_SPAN_MM * MIN_OPENING_SPAN_MM ? best : null;
}

function toOpeningKind(opening: Record<string, unknown>): "door" | "window" | "pass" {
  const kind = (getString(opening.type) || getString(opening.tp)).toLowerCase();

  if (kind.includes("door")) {
    return "door";
  }
  if (kind.includes("window")) {
    return "window";
  }
  return "pass";
}

function toOpeningHostThickness(
  opening: Record<string, unknown>,
  thicknessById: Map<string, number>,
): number {
  const segmentInfo = getRecordList(opening.segmentInfos)[0];
  const hostId = getString(getArray(segmentInfo?.hosts)[0]) || getString(opening.hostId);
  return thicknessById.get(hostId) ?? DEFAULT_WALL_THICKNESS_MM;
}

// 空间形状缓存:用于判断开门弧应朝向哪一侧。多边形预映射到屏幕坐标,
// 与门符号渲染同坐标系,翻转/缩放下判定与视觉永远一致
type RoomShape = {
  area: number;
  points: Point2D[];
};

// 空调机位:数据中以 room 存在(name 为 "AC"/含"空调"),是户外构造而非室内空间
export function isAcRoomName(name: string): boolean {
  return /^ac$/i.test(name.trim()) || name.includes("空调");
}

function toShape(points: Point2D[], mapper: StageMapper): RoomShape {
  const mapped = points.map((point) => toStagePoint(point, mapper));
  return { area: Math.abs(polygonArea(mapped)), points: mapped };
}

function roomName(room: Record<string, unknown>): string {
  return getString(room.name) || getString(room.roomName);
}

// 室内空间(门弧朝向/户外墙判定用),空调机位不参与
function toRoomShapes(
  sourceRooms: Record<string, unknown>[],
  mapper: StageMapper,
): RoomShape[] {
  return sourceRooms
    .filter((room) => !isAcRoomName(roomName(room)))
    .map(toRoomPoints)
    .filter((points) => points.length >= 3)
    .map((points) => toShape(points, mapper));
}

function toAcShapes(
  sourceRooms: Record<string, unknown>[],
  mapper: StageMapper,
): RoomShape[] {
  return sourceRooms
    .filter((room) => isAcRoomName(roomName(room)))
    .map(toRoomPoints)
    .filter((points) => points.length >= 3)
    .map((points) => toShape(points, mapper));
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

// 数据没有门的内/外开方向,启发式:按制图习惯默认"朝内开"——两侧都容得下弧时,
// 弧朝面积更小的空间(卧室/卫浴/厨房),避免所有门弧挤向同一条走廊互相交叠;
// 采样点不落在任何房间内的一侧视为不可行(户外或弧放不下的浅空间),绝不选取
function shouldFlipDoorArc(
  hinge: Point2D,
  target: Point2D,
  roomShapes: RoomShape[],
): boolean {
  const deltaX = target.x - hinge.x;
  const deltaY = target.y - hinge.y;
  const width = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (width < 1) {
    return false;
  }

  const dirX = deltaX / width;
  const dirY = deltaY / width;
  const centerX = hinge.x + dirX * width * 0.45;
  const centerY = hinge.y + dirY * width * 0.45;
  const offsetX = -dirY * width * 0.45;
  const offsetY = dirX * width * 0.45;
  const plusScore = doorSideScore(
    { x: centerX + offsetX, y: centerY + offsetY },
    roomShapes,
  );
  const minusScore = doorSideScore(
    { x: centerX - offsetX, y: centerY - offsetY },
    roomShapes,
  );

  if (minusScore <= 0) {
    return false;
  }
  if (plusScore <= 0) {
    return true;
  }
  return minusScore < plusScore;
}

// 门符号:容器为门宽见方的正方形,origin 固定在铰链角;门扇沿容器左边,弧连接扇末端与墙洞另一端
function toDoorSymbol(
  id: string,
  span: Segment2D,
  openSide: string,
  wallThickness: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
): PlanOpening | null {
  const hingeFirst = openSide !== "right";
  const hinge = toStagePoint(hingeFirst ? span.p0 : span.p1, mapper);
  const target = toStagePoint(hingeFirst ? span.p1 : span.p0, mapper);
  const deltaX = target.x - hinge.x;
  const deltaY = target.y - hinge.y;
  const width = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (width < 1) {
    return null;
  }

  const flip = shouldFlipDoorArc(hinge, target, roomShapes);
  const rotation = (Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3);
  const gapThickness = Math.max(wallThickness, MIN_OPENING_STAGE_THICKNESS);
  return {
    gapStyleText: [
      `top: ${toRpx(-gapThickness / 2)}`,
      `height: ${toRpx(gapThickness)}`,
    ].join("; "),
    id,
    kind: "door",
    kindClass: "opening-type-door",
    styleText: [
      `left: ${toRpx(hinge.x)}`,
      `top: ${toRpx(hinge.y)}`,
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

// 门按类型与宽度分流:推拉/宽洞门画错位扇线,宽平开门拆成对开双扇,普通门画单扇弧
function toDoorSymbols(
  id: string,
  opening: Record<string, unknown>,
  span: Segment2D,
  wallThickness: number,
  mapper: StageMapper,
  roomShapes: RoomShape[],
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
  if (spanWidth <= DOUBLE_DOOR_MIN_SPAN_MM) {
    return [toDoorSymbol(id, span, openSide, wallThickness, mapper, roomShapes)];
  }

  // 对开双扇:铰链分别在洞口两端,两扇在中点相接
  const mid = {
    x: (span.p0.x + span.p1.x) / 2,
    y: (span.p0.y + span.p1.y) / 2,
  };
  return [
    toDoorSymbol(
      `${id}-l`,
      { p0: span.p0, p1: mid },
      "left",
      wallThickness,
      mapper,
      roomShapes,
    ),
    toDoorSymbol(
      `${id}-r`,
      { p0: mid, p1: span.p1 },
      "right",
      wallThickness,
      mapper,
      roomShapes,
    ),
  ];
}

function toOpeningSegments(
  openings: Record<string, unknown>[],
  mapper: StageMapper,
  thicknessById: Map<string, number>,
  roomShapes: RoomShape[],
  acShapes: RoomShape[],
): PlanOpening[] {
  const symbols: PlanOpening[] = [];

  for (const opening of openings) {
    const span = toOpeningSpan(toOpeningPoints(opening));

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

    let candidates: (PlanOpening | null)[];
    if (kind === "door") {
      candidates = toDoorSymbols(id, opening, span, wallThickness, mapper, roomShapes);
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
): PlanElement[] {
  return elements
    .map((element, index): PlanElement | null => {
      const points = toStructureElementPoints(element);
      const styleText = toPolygonStyleText(points, mapper);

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
        name,
        planStyleText: toPolygonStyleText(points, mapper),
        sortOrder: getNumber(room.displayOrder) ?? getNumber(room.display_order) ?? index,
        typeClass: `room-type-${toClassSuffix(roomType) || "unknown"}`,
      };
    })
    .filter((room): room is ConfirmRoom => room !== null)
    .sort((left, right) => left.sortOrder - right.sortOrder);
}

export function toConfirmStructure(structureSnapshot: StructureSnapshot): ConfirmStructure {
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
      structureElements: [],
      wallSegments: [],
    };
  }

  const mapper = createStageMapper(
    expandBounds(globalBounds),
    PLAN_STAGE_WIDTH,
    PLAN_STAGE_HEIGHT,
  );
  const thicknessById = toWallThicknessById(sourceWalls);
  const roomShapes = toRoomShapes(sourceRooms, mapper);
  const acShapes = toAcShapes(sourceRooms, mapper);
  return {
    openingSegments: toOpeningSegments(
      sourceOpenings,
      mapper,
      thicknessById,
      roomShapes,
      acShapes,
    ),
    rooms: toConfirmRooms(sourceRooms, mapper),
    structureElements: toStructureElements(sourceElements, mapper),
    wallSegments: toWallSegments(sourceWalls, mapper, roomShapes, acShapes),
  };
}
