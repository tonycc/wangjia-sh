import polygonClipping from "polygon-clipping";
import type { MultiPolygon, Pair } from "polygon-clipping";
import type { Point } from "./model";

const clip = polygonClipping;
export type { MultiPolygon } from "polygon-clipping";
export const sub = (a: Point, b: Point): Point => ({ x: a.x - b.x, y: a.y - b.y });
export const add = (a: Point, b: Point): Point => ({ x: a.x + b.x, y: a.y + b.y });
export const mul = (a: Point, k: number): Point => ({ x: a.x * k, y: a.y * k });
export const dot = (a: Point, b: Point): number => a.x * b.x + a.y * b.y;
export const cross = (a: Point, b: Point): number => a.x * b.y - a.y * b.x;
export const length = (a: Point): number => Math.hypot(a.x, a.y);
export const distance = (a: Point, b: Point): number => length(sub(a, b));
export const unit = (a: Point): Point => mul(a, 1 / (length(a) || 1));
export const lerp = (a: Point, b: Point, t: number): Point => add(a, mul(sub(b, a), t));
export const normal = (a: Point): Point => ({ x: -a.y, y: a.x });
export function projection(p: Point, a: Point, b: Point): number {
  const v = sub(b, a);
  return dot(sub(p, a), v) / (dot(v, v) || 1);
}
export function segmentDistance(p: Point, a: Point, b: Point): number {
  return distance(p, lerp(a, b, Math.max(0, Math.min(1, projection(p, a, b)))));
}
export function signedArea(points: Point[]): number {
  return points.reduce((s, p, i) => s + cross(p, points[(i + 1) % points.length]), 0) / 2;
}
export function polygon(points: Point[]): MultiPolygon {
  return [[points.map(p => [p.x, p.y] as Pair)]];
}
export function area(p: MultiPolygon): number {
  return p.reduce((s, rings) => s + rings.reduce((v, ring, i) => v
    + (i === 0 ? 1 : -1) * Math.abs(signedArea(ring.map(([x, y]) => ({ x, y })))), 0), 0);
}
// 门洞阈值与裁剪使用相同数值精度；仅计算时取整，不改写文档尺寸。
export const millimeterPrecision = (value: number): number => Math.round(value * 1000) / 1000;
// 仅统一裁剪副本到 0.001mm，消除近重合边的浮点噪声；文档坐标不变。
// 所有布尔运算使用同一精度，避免扣墙、相交和合并对边界的判断不一致。
function clippingInput(p: MultiPolygon): MultiPolygon {
  return p.map(rings => rings.map(ring => ring.map(([x, y]): Pair => [millimeterPrecision(x), millimeterPrecision(y)])));
}
export const intersection = (a: MultiPolygon, b: MultiPolygon): MultiPolygon => clip.intersection(clippingInput(a), clippingInput(b));
export const difference = (a: MultiPolygon, ...b: MultiPolygon[]): MultiPolygon => b.length ? clip.difference(clippingInput(a), ...b.map(clippingInput)) : a;
export const union = (a: MultiPolygon, ...b: MultiPolygon[]): MultiPolygon => clip.union(clippingInput(a), ...b.map(clippingInput));
// 布置检查的热点只比较「重叠/越界面积是否超过 1 mm²」。家具、使用区、门区多为凸多边形：
// 以凸形为裁剪窗口，用 Sutherland–Hodgman 把另一方（可为凹形、带洞、多块）逐环裁剪后求面积，
// 结果与通用布尔运算一致（仅有浮点噪声）；两方都不是凸形时回退到通用布尔运算。
type Ring = Pair[];
const rounded = (ring: Pair[]): Ring => {
  const r = ring.map(([x, y]): Pair => [millimeterPrecision(x), millimeterPrecision(y)]);
  return r.length > 1 && r[0][0] === r[r.length - 1][0] && r[0][1] === r[r.length - 1][1] ? r.slice(0, -1) : r;
};
const convexCache = new WeakMap<MultiPolygon, Ring | null>();
function convexRing(p: MultiPolygon): Ring | null {
  let value = convexCache.get(p);
  if (value !== undefined) return value;
  value = null;
  if (p.length === 1 && p[0].length === 1) {
    const ring = rounded(p[0][0]);
    if (ring.length >= 3 && ring.length <= 16) {
      let sign = 0, convex = true;
      for (let i = 0; i < ring.length && convex; i++) {
        const [ax, ay] = ring[i], [bx, by] = ring[(i + 1) % ring.length], [cx, cy] = ring[(i + 2) % ring.length];
        const z = (bx - ax) * (cy - by) - (by - ay) * (cx - bx);
        if (Math.abs(z) < 1e-9) continue;
        if (!sign) sign = Math.sign(z); else if (Math.sign(z) !== sign) convex = false;
      }
      if (convex && sign) value = sign > 0 ? ring : [...ring].reverse();
    }
  }
  convexCache.set(p, value);
  return value;
}
function ringArea(ring: Ring): number {
  let s = 0;
  for (let i = 0; i < ring.length; i++) { const [x, y] = ring[i], [u, v] = ring[(i + 1) % ring.length]; s += x * v - u * y; }
  return Math.abs(s) / 2;
}
// clip 为逆时针凸多边形；subject 可为任意简单环（凹形也成立，退化的零宽连接不影响面积）。
function clipConvex(subject: Ring, clip: Ring): Ring {
  let output = subject;
  for (let i = 0; i < clip.length && output.length; i++) {
    const [ax, ay] = clip[i], [bx, by] = clip[(i + 1) % clip.length];
    const side = ([x, y]: Pair) => (bx - ax) * (y - ay) - (by - ay) * (x - ax);
    const input = output; output = [];
    for (let j = 0; j < input.length; j++) {
      const p = input[j], q = input[(j + 1) % input.length], sp = side(p), sq = side(q);
      if (sp >= 0) output.push(p);
      if ((sp >= 0) !== (sq >= 0)) { const t = sp / (sp - sq); output.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]); }
    }
  }
  return output;
}
const boundsCache = new WeakMap<MultiPolygon, { minX: number; minY: number; maxX: number; maxY: number }>();
function cachedBounds(p: MultiPolygon) {
  let value = boundsCache.get(p);
  if (!value) { value = bounds(p); boundsCache.set(p, value); }
  return value;
}
const ringsCache = new WeakMap<MultiPolygon, Ring[][]>();
function roundedRings(p: MultiPolygon): Ring[][] {
  let value = ringsCache.get(p);
  if (!value) { value = p.map(rings => rings.map(rounded)); ringsCache.set(p, value); }
  return value;
}
// 区域 p 落在凸形 window 内的面积：外环面积减去洞的面积，多块相加。
function areaWithin(p: MultiPolygon, window: Ring): number {
  return roundedRings(p).reduce((sum, rings) => sum + rings.reduce((v, ring, i) => v + (i === 0 ? 1 : -1) * ringArea(clipConvex(ring, window)), 0), 0);
}
export function overlapArea(a: MultiPolygon, b: MultiPolygon): number {
  if (!a.length || !b.length) return 0;
  const x = cachedBounds(a), y = cachedBounds(b);
  if (x.maxX <= y.minX || y.maxX <= x.minX || x.maxY <= y.minY || y.maxY <= x.minY) return 0;
  const p = convexRing(a);
  if (p) return areaWithin(b, p);
  const q = convexRing(b);
  return q ? areaWithin(a, q) : area(intersection(a, b));
}
// a 超出 region 的面积；a 为凸形时等于 a 的面积减去 region 落在 a 内的面积。
export function outsideArea(a: MultiPolygon, region: MultiPolygon): number {
  const ring = convexRing(a);
  if (!ring) return area(difference(a, region));
  if (!region.length) return ringArea(ring);
  const x = cachedBounds(a), y = cachedBounds(region);
  if (x.maxX <= y.minX || y.maxX <= x.minX || x.maxY <= y.minY || y.maxY <= x.minY) return ringArea(ring);
  return Math.max(0, ringArea(ring) - areaWithin(region, ring));
}
export function contains(p: MultiPolygon, point: Point): boolean {
  const inRing = (ring: Pair[]): boolean => {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [x, y] = ring[i], [u, v] = ring[j];
      if ((y > point.y) !== (v > point.y) && point.x < (u - x) * (point.y - y) / (v - y) + x)
        inside = !inside;
    }
    return inside;
  };
  return p.some(r => inRing(r[0]) && !r.slice(1).some(inRing));
}
export function box(x: number, y: number, width: number, depth: number, rotation = 0): MultiPolygon {
  const a = rotation * Math.PI / 180, u = { x: Math.cos(a), y: Math.sin(a) }, v = normal(u);
  return polygon([[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([i, j]) => add({ x, y }, add(mul(u, i * width / 2), mul(v, j * depth / 2)))));
}
export function wallPolygon(a: Point, b: Point, thickness: number, extend = true): MultiPolygon {
  const u = unit(sub(b, a)), v = normal(u), h = thickness / 2;
  const start = add(a, mul(u, extend ? -h : 0)), end = add(b, mul(u, extend ? h : 0));
  return polygon([add(start, mul(v, -h)), add(end, mul(v, -h)), add(end, mul(v, h)), add(start, mul(v, h))]);
}
export function bounds(p: MultiPolygon) {
  const points = p.flat(2);
  const xs = points.map(v => v[0]), ys = points.map(v => v[1]);
  return { minX: Math.min(...xs), minY: Math.min(...ys), maxX: Math.max(...xs), maxY: Math.max(...ys) };
}
export function anchor(p: MultiPolygon): Point {
  const b = bounds(p), w = b.maxX - b.minX, h = b.maxY - b.minY;
  let cell = Math.max(50, Math.sqrt(w * h / 40000));
  while (Math.ceil(w / cell) * Math.ceil(h / cell) > 40000)
    cell *= 1.01;
  let best: Point | undefined, score = -1;
  const edges = p.flat().flatMap(r => r.slice(0, -1).map((a, i) => [a, r[i + 1]]));
  for (let x = b.minX + cell / 2; x < b.maxX; x += cell)
    for (let y = b.minY + cell / 2; y < b.maxY; y += cell) {
      const point = { x, y };
      if (!contains(p, point))
        continue;
      const d = Math.min(...edges.map(([a, b]) => segmentDistance(point, { x: a[0], y: a[1] }, { x: b[0], y: b[1] })));
      if (d > score) {
        best = point;
        score = d;
      }
    }
  if (!best)
    throw new Error("房间内没有可用锚点，请检查户型结构");
  return best;
}
