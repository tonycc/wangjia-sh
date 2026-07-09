// 家具布局编辑(LI-3):坐标映射 + 客户端即时校验 + 自动吸附朝向。
// 几何逻辑与后端 furniture_layout.py 对齐(itemAabb/校验/吸附),客户端只做即时反馈,
// 出界/重叠红框提示;压门等复杂约束由后端 saveLayoutOverride 权威校验(提交时 422)。
import type { FurnitureItemView } from "../../services/api";
import type { GeometryBounds, Point2D } from "./geometry";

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

// 世界坐标 → stage rpx(与 plan-view 同映射,家具与结构俯视图对齐)
export function mapPointToStage(
  point: Point2D,
  bounds: GeometryBounds,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): Point2D {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return {
    x: ((point.x - bounds.minX) / width) * stageW,
    y: ((point.y - bounds.minY) / height) * stageH,
  };
}

// stage rpx → 世界坐标(拖拽落点反算)
export function unmapStagePoint(
  stageX: number,
  stageY: number,
  bounds: GeometryBounds,
  stageW: number = EDIT_STAGE_WIDTH,
  stageH: number = EDIT_STAGE_HEIGHT,
): Point2D {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return {
    x: bounds.minX + (stageX / stageW) * width,
    y: bounds.minY + (stageY / stageH) * height,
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
