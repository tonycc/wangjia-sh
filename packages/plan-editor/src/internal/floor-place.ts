import { add, area, bounds, box, contains, cross, difference, distance, intersection, lerp, millimeterPrecision, polygon, projection, signedArea, sub, union, type MultiPolygon } from "./geometry";
import type { Furniture, Point } from "./model";
import type { Region } from "./projection";

export type Footprint = Pick<Furniture, "width" | "depth" | "rotation">;

// 家具与两墙间距相等时，中心只剩一条线可放；让出 1mm 使其仍能放入。
const EXACT_FIT_MM = 1;
// 让出后普通墙边也会多出约 1mm，这一圈以内的不算新增的空处。
const EXACT_FIT_MARGIN_MM = 3;
// 斜墙的锐角处会多出不足 1mm 的碎片，比这更短的不是凹位。
const MIN_NICHE_MM = 50;

function hull(points: Point[]): Point[] {
  const sorted = [...points].sort((a, b) => a.x - b.x || a.y - b.y);
  const half = (list: Point[]): Point[] => {
    const chain: Point[] = [];
    for (const p of list) {
      while (chain.length > 1 && cross(sub(chain[chain.length - 1], chain[chain.length - 2]), sub(p, chain[chain.length - 1])) <= 0) chain.pop();
      chain.push(p);
    }
    return chain.slice(0, -1);
  };
  return [...half(sorted), ...half(sorted.reverse())];
}

/** 凸形的各顶点按 corners 外扩后的外形。 */
const spread = (points: Point[], corners: Point[]): MultiPolygon => polygon(hull(points.flatMap(p => corners.map(c => add(p, c)))));

/** 家具碰到障碍物时，其中心所在的全部位置。 */
function blockedCenters(obstacle: MultiPolygon, corners: Point[]): MultiPolygon[] {
  return obstacle.flatMap(([ring]) => {
    const points = ring.map(([x, y]) => ({ x, y })), outline = hull(points);
    if (Math.abs(signedArea(outline)) - area([[ring]]) <= 1) return [spread(points, corners)];
    // 凹形的柱子逐边外扩。
    return [[[ring]], ...points.map((p, i) => spread([p, points[(i + 1) % points.length]], corners))];
  });
}

/** 家具中心在房间内可停放的范围：整件家具都不与墙、柱子重叠；虚拟分区不算墙。 */
export function freeCenters(region: Region, obstacles: MultiPolygon[], size: Footprint): MultiPolygon {
  const room = bounds(region.polygon);
  const free = (slack: number): MultiPolygon => {
    const corners = box(0, 0, Math.max(1, size.width - slack * 2), Math.max(1, size.depth - slack * 2), size.rotation)[0][0].map(([x, y]) => ({ x, y }));
    const blocked = obstacles.flatMap(o => blockedCenters(o, corners)).filter(p => {
      const b = bounds(p);
      return b.minX < room.maxX && b.maxX > room.minX && b.minY < room.maxY && b.maxY > room.minY;
    });
    return difference(region.polygon, ...blocked);
  };
  const exact = free(0), loose = free(EXACT_FIT_MM);
  // 只补回正好等宽的凹位，其余位置仍严格贴墙。
  const margin = box(0, 0, EXACT_FIT_MARGIN_MM * 2, EXACT_FIT_MARGIN_MM * 2)[0][0].map(([x, y]) => ({ x, y }));
  const edges = exact.flat().flatMap(ring => ring.map(([x, y], i) => {
    const [u, v] = ring[(i + 1) % ring.length];
    return spread([{ x, y }, { x: u, y: v }], margin);
  }));
  if (!exact.length || !loose.length) return loose;
  const niches = difference(loose, exact, ...edges).filter(part => {
    const b = bounds([part]);
    return Math.hypot(b.maxX - b.minX, b.maxY - b.minY) >= MIN_NICHE_MM;
  });
  return [...exact, ...niches];
}

/** 范围内离 point 最近的位置；范围为空时返回 null。 */
export function nearestCenter(free: MultiPolygon, point: Point): Point | null {
  if (contains(free, point)) return point;
  let best: Point | null = null, score = Infinity;
  for (const ring of free.flat()) for (let i = 0; i < ring.length; i++) {
    const [x, y] = ring[i], [u, v] = ring[(i + 1) % ring.length], a = { x, y }, b = { x: u, y: v };
    const p = lerp(a, b, Math.max(0, Math.min(1, projection(point, a, b)))), d = distance(p, point);
    if (d < score) { best = p; score = d; }
  }
  return best && { x: millimeterPrecision(best.x), y: millimeterPrecision(best.y) };
}

/** 改尺寸时宽（x）、深（y）方向各自不动的一侧：1 为局部正方向，-1 为负方向，0 为两侧同时伸缩。 */
export interface FixedSides { x: -1 | 0 | 1; y: -1 | 0 | 1 }

// 离墙不超过 20mm 视为靠墙。
const AGAINST_WALL_MM = 20;

const localToWorld = (x: number, y: number, rotation: number): Point => {
  const angle = rotation * Math.PI / 180, cos = Math.cos(angle), sin = Math.sin(angle);
  return { x: x * cos - y * sin, y: x * sin + y * cos };
};

/** 图纸方向的位移换算到家具自身的宽、深方向。 */
export const toLocal = (offset: Point, rotation: number): Point => localToWorld(offset.x, offset.y, -rotation);

/** 家具靠墙的一侧；至少半边贴着墙或柱子才算，两侧都靠墙时为 0。 */
export function wallSides(obstacles: MultiPolygon[], item: Footprint & Point): FixedSides {
  const against = (x: number, y: number): boolean => {
    const reach = localToWorld(x * (item.width / 2 + AGAINST_WALL_MM), y * (item.depth / 2 + AGAINST_WALL_MM), item.rotation);
    const probe = box(item.x + reach.x, item.y + reach.y, x ? 1 : item.width, y ? 1 : item.depth, item.rotation);
    // 墙体之间可能重叠，先合并再量。
    const [first, ...rest] = obstacles.map(o => intersection(probe, o)).filter(part => part.length);
    return first !== undefined && area(union(first, ...rest)) >= area(probe) / 2;
  };
  const side = (negative: boolean, positive: boolean) => negative === positive ? 0 : positive ? 1 : -1;
  return { x: side(against(-1, 0), against(1, 0)), y: side(against(0, -1), against(0, 1)) };
}

/** 由 base 改为 size 的宽深后的中心，base.sides 指定的一侧不动。 */
export function resizedCenter(base: Footprint & Point & { sides: FixedSides }, size: { width: number; depth: number }): Point {
  const shift = localToWorld(base.sides.x * (base.width - size.width) / 2, base.sides.y * (base.depth - size.depth) / 2, base.rotation);
  return { x: millimeterPrecision(base.x + shift.x), y: millimeterPrecision(base.y + shift.y) };
}
