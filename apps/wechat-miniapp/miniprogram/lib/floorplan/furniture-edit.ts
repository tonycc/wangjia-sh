// 家具布局编辑(布局页编辑模式):客户端即时校验 + 自动吸附朝向。
// 几何逻辑与后端 furniture_layout.py 对齐(itemAabb/校验/吸附),客户端只做即时反馈。
// 唯一拦截项「家具不出房间」(压门/重叠已放开,用户自由摆放),后端保存时同口径复核。
// 渲染与坐标映射统一在 plan-view.toFurnitureOverlay(与结构层同一 mapper)。
import type { FurnitureItemView } from "../../services/api";
import type { Point2D } from "./geometry";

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
  kind: "out_of_bounds";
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

// 客户端即时校验(局部坐标):唯一拦截项「家具不出房间」;后端保存时同口径权威复核
export function validateFurniture(
  items: EditableFurniture[],
  polygonLocal: Point2D[],
): EditViolation[] {
  const violations: EditViolation[] = [];
  for (const item of items) {
    const aabb = aabbOf(
      furnitureCorners(item.xMm, item.yMm, item.widthMm, item.depthMm, item.orientationDeg),
    );
    if (!polygonContainsAabb(aabb, polygonLocal)) {
      violations.push({ slotId: item.slotId, kind: "out_of_bounds" });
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


