// 家具布局编辑(LI-3):坐标映射 + 客户端即时校验 + 自动吸附朝向。
// 几何逻辑与后端 furniture_layout.py 对齐(itemAabb/校验/吸附),客户端只做即时反馈,
// 出界/重叠红框提示;压门等复杂约束由后端 saveLayoutOverride 权威校验(提交时 422)。
import type { FurnitureItemView, StructureLayout } from "../../services/api";
import { FURNITURE_ICONS } from "./furniture-icons";
import {
  buildGeometryBounds,
  expandBounds,
  type GeometryBounds,
  type Point2D,
} from "./geometry";

// 与 plan-view 的 PLAN_STAGE_* 一致,家具图层与结构俯视图共用同一 stage 坐标
export const EDIT_STAGE_WIDTH = 704;
export const EDIT_STAGE_HEIGHT = 880;

export interface EditableFurniture {
  slotId: string;
  name: string;
  role: string;
  xMm: number; // 房间局部中心(相对 origin_world)
  yMm: number;
  widthMm: number;
  depthMm: number;
  heightMm: number;
  orientationDeg: number; // 正面法向(0=+x),靠墙家具朝房间内
}

export interface EditViolation {
  slotId: string;
  kind: "out_of_bounds" | "overlap";
}

export function toEditable(item: FurnitureItemView): EditableFurniture {
  return {
    slotId: item.slot_id,
    name: item.name,
    role: item.role,
    xMm: item.x_mm,
    yMm: item.y_mm,
    widthMm: item.width_mm,
    depthMm: item.depth_mm,
    heightMm: item.height_mm,
    orientationDeg: item.orientation_deg,
  };
}

export function toOverrideItem(item: EditableFurniture): FurnitureItemView {
  return {
    slot_id: item.slotId,
    name: item.name,
    role: item.role,
    x_mm: item.xMm,
    y_mm: item.yMm,
    width_mm: item.widthMm,
    depth_mm: item.depthMm,
    height_mm: item.heightMm,
    orientation_deg: item.orientationDeg,
  };
}

export interface StageTransform {
  scale: number; // rpx per world-mm(等比,x/y 同尺度→房间不变形)
  offsetX: number; // 居中偏移
  offsetY: number;
}

// 等比缩放 + 居中:世界 bounds 完整放进 stage,不拉伸(真平面图观感 + 旋转不变形)
export function stageTransform(
  bounds: GeometryBounds,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): StageTransform {
  const worldW = Math.max(bounds.maxX - bounds.minX, 1);
  const worldH = Math.max(bounds.maxY - bounds.minY, 1);
  const scale = Math.min(stageW / worldW, stageH / worldH);
  return {
    scale,
    offsetX: (stageW - worldW * scale) / 2,
    offsetY: (stageH - worldH * scale) / 2,
  };
}

// 世界坐标 → stage rpx(等比 + 居中)。世界 y 向北、屏幕 y 向下,翻转 y 使北朝上,
// 与户型确认页 2D 图和酷家乐官方缩略图朝向一致
export function mapPointToStage(
  point: Point2D,
  bounds: GeometryBounds,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): Point2D {
  const t = stageTransform(bounds, stageW, stageH);
  return {
    x: t.offsetX + (point.x - bounds.minX) * t.scale,
    y: t.offsetY + (bounds.maxY - point.y) * t.scale,
  };
}

// stage rpx → 世界坐标(拖拽落点反算,与 mapPointToStage 互逆)
export function unmapStagePoint(
  stageX: number,
  stageY: number,
  bounds: GeometryBounds,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): Point2D {
  const t = stageTransform(bounds, stageW, stageH);
  return {
    x: bounds.minX + (stageX - t.offsetX) / t.scale,
    y: bounds.maxY - (stageY - t.offsetY) / t.scale,
  };
}

// 旋转矩形 4 角(orientation=正面法向、面宽沿切向,与后端 _item_aabb 一致)
export function furnitureCorners(
  cx: number,
  cy: number,
  widthMm: number,
  depthMm: number,
  orientationDeg: number,
): Point2D[] {
  const theta = (orientationDeg * Math.PI) / 180;
  const nx = Math.cos(theta);
  const ny = Math.sin(theta);
  const tx = -ny;
  const ty = nx;
  const hw = widthMm / 2;
  const hd = depthMm / 2;
  return [
    { x: cx + tx * hw + nx * hd, y: cy + ty * hw + ny * hd },
    { x: cx - tx * hw + nx * hd, y: cy - ty * hw + ny * hd },
    { x: cx - tx * hw - nx * hd, y: cy - ty * hw - ny * hd },
    { x: cx + tx * hw - nx * hd, y: cy + ty * hw - ny * hd },
  ];
}

type Aabb = [number, number, number, number];

function aabbOf(corners: Point2D[]): Aabb {
  const xs = corners.map((c) => c.x);
  const ys = corners.map((c) => c.y);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function aabbOverlap(a: Aabb, b: Aabb): boolean {
  return a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
}

function pointInPolygon(x: number, y: number, polygon: Point2D[]): boolean {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const xi = polygon[i].x;
    const yi = polygon[i].y;
    const xj = polygon[j].x;
    const yj = polygon[j].y;
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

function polygonContainsAabb(aabb: Aabb, polygon: Point2D[]): boolean {
  const [minX, minY, maxX, maxY] = aabb;
  const corners: Point2D[] = [
    { x: minX, y: minY },
    { x: maxX, y: minY },
    { x: maxX, y: maxY },
    { x: minX, y: maxY },
  ];
  return corners.every((c) => pointInPolygon(c.x, c.y, polygon));
}

// 客户端即时校验(局部坐标):出界 + 重叠。压门/通道等由后端权威校验
export function validateFurniture(
  items: EditableFurniture[],
  polygonLocal: Point2D[],
): EditViolation[] {
  const boxes = items.map((item) => ({
    item,
    aabb: aabbOf(
      furnitureCorners(item.xMm, item.yMm, item.widthMm, item.depthMm, item.orientationDeg),
    ),
  }));
  const violations: EditViolation[] = [];
  for (const { item, aabb } of boxes) {
    if (!polygonContainsAabb(aabb, polygonLocal)) {
      violations.push({ slotId: item.slotId, kind: "out_of_bounds" });
    }
  }
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      if (aabbOverlap(boxes[i].aabb, boxes[j].aabb)) {
        violations.push({ slotId: boxes[i].item.slotId, kind: "overlap" });
      }
    }
  }
  return violations;
}

function pointSegmentDistance(p: Point2D, a: Point2D, b: Point2D): number {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const seg2 = dx * dx + dy * dy;
  if (seg2 < 1e-9) {
    return Math.hypot(p.x - a.x, p.y - a.y);
  }
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / seg2));
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}

// 自动吸附朝向:家具中心 → 最近墙的内法向(落位后背靠墙、正面朝房间内)
export function snapOrientation(cx: number, cy: number, polygonLocal: Point2D[]): number {
  const n = polygonLocal.length;
  if (n < 3) {
    return 0;
  }
  const centroid = polygonLocal.reduce(
    (acc, p) => ({ x: acc.x + p.x / n, y: acc.y + p.y / n }),
    { x: 0, y: 0 },
  );
  let bestOrientation = 0;
  let bestDist = Infinity;
  for (let i = 0; i < n; i += 1) {
    const a = polygonLocal[i];
    const b = polygonLocal[(i + 1) % n];
    const dist = pointSegmentDistance({ x: cx, y: cy }, a, b);
    if (dist < bestDist) {
      bestDist = dist;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const len = Math.hypot(dx, dy) || 1;
      let nx = -dy / len;
      let ny = dx / len;
      const midX = (a.x + b.x) / 2;
      const midY = (a.y + b.y) / 2;
      if ((centroid.x - midX) * nx + (centroid.y - midY) * ny < 0) {
        nx = -nx;
        ny = -ny;
      }
      bestOrientation = (Math.atan2(ny, nx) * 180) / Math.PI;
    }
  }
  return bestOrientation;
}

// ---- P1 几何布局图渲染:房间上色标注 + 家具图标 ----

export function iconPathFor(name: string): string {
  return FURNITURE_ICONS[name] ?? "";
}

function polygonAreaSqm(polygonLocal: Point2D[]): number {
  let area = 0;
  const n = polygonLocal.length;
  for (let i = 0; i < n; i += 1) {
    const p = polygonLocal[i];
    const q = polygonLocal[(i + 1) % n];
    area += p.x * q.y - q.x * p.y;
  }
  return Math.abs(area) / 2 / 1e6; // mm² → m²
}

export interface RoomRender {
  roomId: string;
  label: string;
  area: string; // "20.5㎡"
  clip: string; // clip-path polygon(% 点),裁出房间形状
  labelStyle: string; // 房名标签定位(质心)
  edges: string[]; // 房间边线(墙)定位样式
}

// 房间多边形(局部)→ 铺满 stage 的色块 + clip-path 裁形 + 质心标签
export function roomRender(
  roomId: string,
  label: string,
  polygonLocal: Point2D[],
  originX: number,
  originY: number,
  bounds: GeometryBounds,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): RoomRender {
  const pts = polygonLocal.map((p) =>
    mapPointToStage({ x: originX + p.x, y: originY + p.y }, bounds, stageW, stageH),
  );
  const clip =
    "polygon(" +
    pts
      .map(
        (p) =>
          `${((p.x / stageW) * 100).toFixed(2)}% ${((p.y / stageH) * 100).toFixed(2)}%`,
      )
      .join(", ") +
    ")";
  const cx = pts.reduce((acc, p) => acc + p.x, 0) / (pts.length || 1);
  const cy = pts.reduce((acc, p) => acc + p.y, 0) / (pts.length || 1);
  const edges = pts.map((p, i) => {
    const q = pts[(i + 1) % pts.length];
    const len = Math.hypot(q.x - p.x, q.y - p.y);
    const angle = (Math.atan2(q.y - p.y, q.x - p.x) * 180) / Math.PI;
    return `left:${p.x}rpx;top:${p.y}rpx;width:${len}rpx;transform:rotate(${angle}deg);`;
  });
  const sqm = polygonAreaSqm(polygonLocal);
  return {
    roomId,
    label,
    area: sqm > 0 ? `${sqm.toFixed(1)}㎡` : "",
    clip,
    labelStyle: `left:${cx}rpx;top:${cy}rpx;`,
    edges,
  };
}

export interface FurnitureRender {
  slotId: string;
  name: string;
  icon: string; // 图标路径;空=回退色块
  style: string; // 中心定位 + 占位框尺寸 + 按朝向旋转
  invalid: boolean;
}

// 家具 → 图标渲染数据。图标正面朝下(屏幕 +y);朝向法向 orientation 定义在世界坐标系
// (0=+x,逆时针),屏幕 y 翻转后世界角 θ 对应屏幕角 -θ,故 rotate(-orientation-90)。
// 缺图标(icon="")时页面回退成色块。
export function furnitureRender(
  item: EditableFurniture,
  originX: number,
  originY: number,
  bounds: GeometryBounds,
  invalid: boolean,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): FurnitureRender {
  const t = stageTransform(bounds, stageW, stageH);
  const center = mapPointToStage(
    { x: originX + item.xMm, y: originY + item.yMm },
    bounds,
    stageW,
    stageH,
  );
  const w = item.widthMm * t.scale;
  const d = item.depthMm * t.scale;
  const style =
    `left:${center.x - w / 2}rpx;top:${center.y - d / 2}rpx;` +
    `width:${w}rpx;height:${d}rpx;transform:rotate(${-item.orientationDeg - 90}deg);`;
  return {
    slotId: item.slotId,
    name: item.name,
    icon: iconPathFor(item.name),
    style,
    invalid,
  };
}

export interface LayoutRenderRoom {
  roomId: string;
  label: string;
  area: string;
  clip: string;
  labelStyle: string;
  edges: string[];
  items: FurnitureRender[];
}

export interface LayoutRender {
  stageWidth: number;
  stageHeight: number;
  rooms: LayoutRenderRoom[];
}

// 只读几何俯视图:结构布局 → 房间上色/边线/标注 + 家具图标(含校验红框)。
// 与 layout-edit 的 buildEditState+renderRooms 同一套映射,但不持有可变状态,
// 供 layout-confirm 直接展示(P1b:替换 AI 彩平图)。
export function buildLayoutRender(layout: StructureLayout): LayoutRender {
  const worldPolys: Point2D[][] = layout.rooms.map((room) =>
    (room.polygon ?? []).map((p) => ({
      x: room.origin_world_x + p[0],
      y: room.origin_world_y + p[1],
    })),
  );
  const rawBounds = buildGeometryBounds(worldPolys);
  if (!rawBounds) {
    return { stageWidth: EDIT_STAGE_WIDTH, stageHeight: EDIT_STAGE_HEIGHT, rooms: [] };
  }
  const bounds = expandBounds(rawBounds);
  const rooms = layout.rooms.map((room) => {
    const polygonLocal = (room.polygon ?? []).map((p) => ({ x: p[0], y: p[1] }));
    const items = room.items.map(toEditable);
    const invalid = new Set(validateFurniture(items, polygonLocal).map((v) => v.slotId));
    const rr = roomRender(
      room.room_id,
      room.room_label,
      polygonLocal,
      room.origin_world_x,
      room.origin_world_y,
      bounds,
    );
    const renderedItems = items.map((item) =>
      furnitureRender(item, room.origin_world_x, room.origin_world_y, bounds, invalid.has(item.slotId)),
    );
    return {
      roomId: rr.roomId,
      label: rr.label,
      area: rr.area,
      clip: rr.clip,
      labelStyle: rr.labelStyle,
      edges: rr.edges,
      items: renderedItems,
    };
  });
  return { stageWidth: EDIT_STAGE_WIDTH, stageHeight: EDIT_STAGE_HEIGHT, rooms };
}
