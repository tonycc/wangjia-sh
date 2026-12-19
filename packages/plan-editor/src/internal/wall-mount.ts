import data from "./catalog";
import { isWallMounted } from "./floor-items";
import { add, box, contains, cross, distance, dot, millimeterPrecision, mul, normal, overlapArea, polygon, sub, unit, type MultiPolygon } from "./geometry";
import type { Document, Furniture, Point } from "./model";
import type { Region } from "./projection";

export const WALL_MOUNT_SNAP_MM = 300;
export const MIN_WALL_MOUNT_WIDTH_MM = 100;
// 裁剪精度、坐标取整与相邻摆放的误差都在此以内；仅接触不算冲突。
const TOLERANCE_MM = 2;
const ANGLE_TOLERANCE = 0.01;
// 自动布局的靠墙家具离墙 10mm，床头侧靠等取整后略有出入。
const BACKED_GAP_MM = 50;

interface Span { start: number; end: number }

/** 房间内一段连续、可挂装的实体墙面：已扣除转角处相邻墙与柱子占用的部分，共线的墙段合并为一段。 */
export interface WallFace extends Span {
  roomId: string;
  /** 墙面线上的参考点；start / end 为沿 along 方向到该点的距离。 */
  origin: Point;
  along: Point;
  /** 指向房间内的法线。 */
  inward: Point;
  floor: number;
  ceiling: number;
  walls: (Span & { bottom: number; top: number })[];
  openings: (Span & { bottom: number; top: number })[];
  /** 全屋的梁；是否相碰按墙饰的实际占地判断。 */
  beams: Beam[];
}
interface Beam { polygon: MultiPolygon; bottom: number; top: number }

/**
 * detached 未靠墙；opening 与门窗冲突；beam 与低梁冲突；overflow 超出墙面；overlap 与其他墙饰重叠。
 */
export type WallMountIssueKind = "detached" | "opening" | "beam" | "overflow" | "overlap";
export interface WallMountIssue { furnitureId: string; kind: WallMountIssueKind }

const overlaps = (a: Span, b: Span): boolean => Math.min(a.end, b.end) - Math.max(a.start, b.start) > TOLERANCE_MM;
const vertical = (s: { bottom: number; top: number }): Span => ({ start: s.bottom, end: s.top });

export function defaultElevation(categoryId: string): number {
  const category = (data.categories as Record<string, { elevation?: number }>)[categoryId];
  return isWallMounted({ categoryId }) ? category?.elevation ?? 0 : 0;
}

/** 列出全部可挂装墙面；以房间净地面的边界为准，虚拟墙与柱子不产生墙面。 */
export function wallFaces(document: Document, regions: Region[]): WallFace[] {
  const faces: WallFace[] = [];
  const walls = Object.entries(document.walls).flatMap(([id, wall]) => {
    const a = document.nodes[wall.a], b = document.nodes[wall.b];
    if (wall.structure === "virtual" || !a || !b || distance(a, b) <= TOLERANCE_MM) return [];
    const openings = Object.values(document.openings).filter(o => o.wallId === id);
    return [{ wall, a, u: unit(sub(b, a)), length: distance(a, b), openings }];
  });
  const beams = Object.values(document.structuralElements).flatMap(({ kind, polygon: outline, bottom, top }) =>
    kind === "beam" && bottom != null && top != null ? [{ polygon: polygon(outline), bottom, top }] : []);
  for (const region of regions) {
    const { floorElevation = 0, ceilingHeight } = region.room;
    for (const ring of region.polygon.flat()) for (let i = 0; i < ring.length; i++) {
      const p = { x: ring[i][0], y: ring[i][1] }, next = ring[(i + 1) % ring.length], q = { x: next[0], y: next[1] };
      const size = distance(p, q);
      if (size <= TOLERANCE_MM) continue;
      const along = unit(sub(q, p)), left = normal(along), middle = mul(add(p, q), 0.5);
      const inward = contains(region.polygon, add(middle, mul(left, TOLERANCE_MM))) ? left : mul(left, -1);
      for (const { wall, a, u, length, openings } of walls) {
        if (Math.abs(cross(along, u)) > ANGLE_TOLERANCE) continue;
        if (Math.abs(dot(sub(middle, a), inward) - wall.thickness / 2) > TOLERANCE_MM) continue;
        // 把墙上的区间换算到当前边的方向；墙体两端各有半个墙厚的延伸，与净地面的扣墙方式一致。
        const base = dot(sub(a, p), along), sign = Math.sign(dot(u, along));
        const project = (from: number, to: number): Span => {
          const s = base + sign * from, e = base + sign * to;
          return { start: Math.min(s, e), end: Math.max(s, e) };
        };
        const body = project(-wall.thickness / 2, length + wall.thickness / 2);
        const start = Math.max(0, body.start), end = Math.min(size, body.end);
        if (end - start <= TOLERANCE_MM) continue;
        faces.push({
          roomId: region.id, origin: p, along, inward, start, end, floor: floorElevation, ceiling: floorElevation + ceilingHeight,
          walls: [{ start, end, bottom: wall.bottom, top: wall.top }],
          beams,
          openings: openings.map(o => ({ ...project(o.offset - o.width / 2, o.offset + o.width / 2), bottom: wall.bottom + o.sill, top: wall.bottom + o.head })),
        });
      }
    }
  }
  return mergeFaces(faces);
}

function mergeFaces(faces: WallFace[]): WallFace[] {
  const merged: WallFace[] = [];
  for (const face of faces) {
    let current = face;
    // 新的一段可能同时接上两侧已合并的墙面，因此逐个并入。
    for (let i = merged.length - 1; i >= 0; i--) {
      const other = merged[i];
      if (other.roomId !== current.roomId || dot(other.inward, current.inward) < 1 - ANGLE_TOLERANCE ** 2) continue;
      if (Math.abs(dot(sub(current.origin, other.origin), other.inward)) > TOLERANCE_MM) continue;
      const sign = Math.sign(dot(current.along, other.along)), base = dot(sub(current.origin, other.origin), other.along);
      const convert = <T extends Span>(s: T): T => {
        const x = base + sign * s.start, y = base + sign * s.end;
        return { ...s, start: Math.min(x, y), end: Math.max(x, y) };
      };
      const span = convert({ start: current.start, end: current.end });
      if (span.start > other.end + TOLERANCE_MM || span.end < other.start - TOLERANCE_MM) continue;
      current = { ...other, start: Math.min(other.start, span.start), end: Math.max(other.end, span.end),
        walls: [...other.walls, ...current.walls.map(convert)], openings: [...other.openings, ...current.openings.map(convert)] };
      merged.splice(i, 1);
    }
    merged.push(current);
  }
  return merged;
}

const position = (face: WallFace, p: Point): number => dot(sub(p, face.origin), face.along);
const offset = (face: WallFace, p: Point): number => dot(sub(p, face.origin), face.inward);
const horizontal = (face: WallFace, f: Furniture): Span => {
  const center = position(face, f);
  return { start: center - f.width / 2, end: center + f.width / 2 };
};

/** 300mm 内最近的墙面；点在房间内时只取该房间一侧，点在墙体内时取最近一侧。 */
export function nearestWallFace(faces: WallFace[], point: Point, depth: number, roomId: string | null): WallFace | null {
  let best: WallFace | null = null, score = WALL_MOUNT_SNAP_MM;
  for (const face of faces) {
    if (roomId !== null && face.roomId !== roomId) continue;
    const t = position(face, point), beyond = Math.max(face.start - t, t - face.end, 0);
    const gap = Math.hypot(beyond, offset(face, point) - depth / 2);
    if (gap <= score && (!best || gap < score)) { best = face; score = gap; }
  }
  return best;
}

/** 背面贴墙、正面朝房间内，并沿墙夹紧在墙面两端之内；墙面不够宽时居中。 */
export function mountOnFace(face: WallFace, f: Pick<Furniture, "x" | "y" | "width" | "depth">): { x: number; y: number; rotation: number } {
  const min = face.start + f.width / 2, max = face.end - f.width / 2;
  const t = min > max ? (face.start + face.end) / 2 : Math.max(min, Math.min(max, position(face, f)));
  const p = add(face.origin, add(mul(face.along, t), mul(face.inward, f.depth / 2)));
  // 家具局部 +Y 为正面。
  const degrees = Math.atan2(-face.inward.x, face.inward.y) * 180 / Math.PI;
  return { x: millimeterPrecision(p.x), y: millimeterPrecision(p.y), rotation: millimeterPrecision((degrees + 360) % 360) % 360 };
}

/** 墙饰当前贴合的墙面；未靠墙时返回 null。 */
export function mountedFace(faces: WallFace[], f: Furniture): WallFace | null {
  const angle = f.rotation * Math.PI / 180, front = { x: -Math.sin(angle), y: Math.cos(angle) };
  return faces.find(face => {
    const t = position(face, f);
    return dot(front, face.inward) > 0 && Math.abs(cross(front, face.inward)) <= ANGLE_TOLERANCE
      && Math.abs(offset(face, f) - f.depth / 2) <= TOLERANCE_MM
      && t >= face.start - TOLERANCE_MM && t <= face.end + TOLERANCE_MM;
  }) ?? null;
}

/** 在家具靠背的墙面上与其居中对齐的挂装位置；背后没有墙面，或居中放不下时返回 null。 */
export function mountBehind(faces: WallFace[], anchor: Furniture, size: Pick<Furniture, "width" | "depth">): ReturnType<typeof mountOnFace> | null {
  const angle = anchor.rotation * Math.PI / 180, front = { x: -Math.sin(angle), y: Math.cos(angle) };
  const face = faces.find(candidate => {
    const t = position(candidate, anchor), gap = offset(candidate, anchor) - anchor.depth / 2;
    return dot(front, candidate.inward) > 0 && Math.abs(cross(front, candidate.inward)) <= ANGLE_TOLERANCE
      && gap >= -TOLERANCE_MM && gap <= BACKED_GAP_MM && t >= candidate.start && t <= candidate.end;
  });
  if (!face) return null;
  const pose = mountOnFace(face, { ...size, x: anchor.x, y: anchor.y });
  return Math.abs(position(face, pose) - position(face, anchor)) <= TOLERANCE_MM ? pose : null;
}

const heights = (face: WallFace, f: Furniture): Span => {
  const start = face.floor + (f.elevation ?? 0);
  return { start, end: start + f.height };
};

// 高度刚好相接不算冲突；占地四边各收进容差，避免墙内与墙面齐平的梁因取整误差被判为相碰。
const hitsBeam = (face: WallFace, f: Furniture): boolean => {
  const { start, end } = heights(face, f), inset = 2 * TOLERANCE_MM;
  const body = box(f.x, f.y, f.width - inset, f.depth - inset, f.rotation);
  return face.beams.some(b => end > b.bottom && start < b.top && overlapArea(b.polygon, body) > 1);
};

/** 从墙面上一点沿指定方向到墙面端点的距离。 */
export function reachOnFace(face: WallFace, p: Point, direction: Point): number {
  return dot(direction, face.along) > 0 ? face.end - position(face, p) : position(face, p) - face.start;
}

/** 沿墙错开自身宽度的首个空位（优先正向、由近及远，避开门窗、低梁与其他墙饰）；没有空位时退回正向一个宽度。 */
export function adjacentOnFace(face: WallFace, f: Furniture, others: Furniture[], faces: WallFace[]): Point {
  const shift = (k: number): Point => add(f, mul(face.along, k * f.width));
  const placed = others.filter(o => isWallMounted(o) && mountedFace(faces, o) === face);
  for (let k = 1; k * f.width <= face.end - face.start; k++) for (const step of [k, -k]) {
    const candidate = { ...f, ...shift(step) }, span = horizontal(face, candidate);
    if (span.start < face.start - TOLERANCE_MM || span.end > face.end + TOLERANCE_MM) continue;
    if (face.openings.some(o => overlaps(span, o) && overlaps(heights(face, candidate), vertical(o)))) continue;
    if (hitsBeam(face, candidate)) continue;
    if (placed.some(o => overlaps(span, horizontal(face, o)) && overlaps(heights(face, candidate), heights(face, o)))) continue;
    return { x: candidate.x, y: candidate.y };
  }
  return shift(1);
}

export function wallMountIssues(document: Document, faces: WallFace[]): WallMountIssue[] {
  const items = Object.entries(document.furniture).filter(([, f]) => isWallMounted(f))
    .map(([id, f]) => ({ id, f, face: mountedFace(faces, f) }));
  return items.flatMap(({ id, f, face }) => {
    const issue = (kind: WallMountIssueKind): WallMountIssue => ({ furnitureId: id, kind });
    if (!face) return [issue("detached")];
    const span = horizontal(face, f), height = heights(face, f), issues: WallMountIssue[] = [];
    if (face.openings.some(o => overlaps(span, o) && overlaps(height, vertical(o)))) issues.push(issue("opening"));
    if (hitsBeam(face, f)) issues.push(issue("beam"));
    const behind = face.walls.filter(w => overlaps(span, w));
    if (span.start < face.start - TOLERANCE_MM || span.end > face.end + TOLERANCE_MM
      || height.end > Math.min(face.ceiling, ...behind.map(w => w.top)) + TOLERANCE_MM
      || height.start < Math.max(...behind.map(w => w.bottom)) - TOLERANCE_MM) issues.push(issue("overflow"));
    if (items.some(o => o.id !== id && o.face === face && overlaps(span, horizontal(face, o.f)) && overlaps(height, heights(face, o.f))))
      issues.push(issue("overlap"));
    return issues;
  });
}
