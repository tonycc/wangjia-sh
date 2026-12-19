import { add, bounds, contains, cross, distance, lerp, mul, normal, sub, unit } from "./geometry";
import { wallMaterialOf } from "./materials";
import type { Document, Point } from "./model";
import { elementSolid, isConcealedRegion, wallLayers, type Region, type Solid } from "./projection";
import { RECESS_TYPE } from "./window-recess";

// 在墙体表面以内取样，避开边界上的数值误差。
const DEPTH_MM = 2;
// 更窄的碎片来自坐标取整，不生成。
const MIN_SIZE_MM = 1;

/** 房间内一块竖直的矩形墙面，已扣除门窗。 */
export interface WallFinish {
  /** 附属飘窗归入所属房间。 */
  roomId: string;
  /** 所在墙体；柱子为 null。 */
  wallId: string | null;
  /** 房间的墙面材质；未设置或不认识时为 null。 */
  materialId: string | null;
  start: Point;
  end: Point;
  /** 指向房间内的法线。 */
  inward: Point;
  bottom: number;
  top: number;
}

interface Source extends Solid { wallId: string | null; along: Point | null; box: ReturnType<typeof bounds> }
interface Piece { source: Source; from: number; to: number; bottom: number; top: number }

/** 列出每个房间的全部墙面，以净地面的边界为准；梁、虚拟分区和隐藏的附属凹位不产生墙面。 */
export function wallFinishes(document: Document, regions: Region[]): WallFinish[] {
  const sources: Source[] = [];
  const collect = (solid: Solid, wallId: string | null, along: Point | null) => {
    if (solid.polygon.length) sources.push({ ...solid, wallId, along, box: bounds(solid.polygon) });
  };
  for (const [id, wall] of Object.entries(document.walls)) {
    const along = unit(sub(document.nodes[wall.b], document.nodes[wall.a]));
    for (const layer of wallLayers(document, id)) collect(layer, id, along);
  }
  for (const [id, element] of Object.entries(document.structuralElements)) {
    const solid = element.kind === "pillar" ? elementSolid(document, id, regions) : null;
    if (solid) collect(solid, null, null);
  }

  const finishes: WallFinish[] = [];
  for (const region of regions) {
    if (isConcealedRegion(region)) continue;
    const roomId = region.room.type === RECESS_TYPE && region.parentRoomId ? region.parentRoomId : region.id;
    const room = document.rooms[roomId];
    if (!room) continue;
    const materialId = wallMaterialOf(room)?.id ?? null;
    const floor = region.room.floorElevation ?? 0;
    for (const ring of region.polygon.flat()) for (let i = 0; i < ring.length; i++) {
      const next = ring[(i + 1) % ring.length];
      const start = { x: ring[i][0], y: ring[i][1] }, end = { x: next[0], y: next[1] };
      const length = distance(start, end);
      if (length < MIN_SIZE_MM) continue;
      // 净地面外环逆时针、内环顺时针，房间始终在左侧；零宽度的折返边因此不会重复生成墙面。
      const along = unit(sub(end, start)), inward = normal(along);
      const shift = mul(inward, -DEPTH_MM);
      for (const piece of edgePieces(sources, add(start, shift), add(end, shift), along, length, floor))
        finishes.push({
          roomId, wallId: piece.source.wallId, materialId, inward,
          start: add(start, mul(along, piece.from)), end: add(start, mul(along, piece.to)),
          bottom: piece.bottom, top: piece.top,
        });
    }
  }
  return finishes;
}

/** 求线段 ab 落在各实体内的部分；多个实体重叠处只保留一个，同一实体相接的部分合并为矩形。 */
function edgePieces(sources: Source[], a: Point, b: Point, along: Point, length: number, floor: number): Piece[] {
  const spans = sources.flatMap((source): Piece[] => {
    const { box, top } = source, bottom = Math.max(floor, source.bottom);
    if (top - bottom < MIN_SIZE_MM || Math.max(a.x, b.x) < box.minX || Math.min(a.x, b.x) > box.maxX
      || Math.max(a.y, b.y) < box.minY || Math.min(a.y, b.y) > box.maxY) return [];
    return insideSpans(source, a, b).map(([from, to]) => ({ source, from: from * length, to: to * length, bottom, top }));
  });
  if (!spans.length) return [];
  // 优先取与该边平行的墙，其次是其他墙的端部，最后是柱子。
  const rank = ({ source }: Piece) => source.along ? Math.abs(cross(source.along, along)) : 2;
  spans.sort((x, y) => rank(x) - rank(y));

  const pieces: Piece[] = [];
  let open: Piece[] = [];
  const cuts = breakpoints(spans.flatMap(s => [s.from, s.to]));
  for (let i = 0; i < cuts.length - 1; i++) {
    const from = cuts[i], to = cuts[i + 1], middle = (from + to) / 2;
    const covering = spans.filter(s => s.from < middle && s.to > middle);
    const levels = breakpoints(covering.flatMap(s => [s.bottom, s.top]));
    const column: Piece[] = [];
    for (let j = 0; j < levels.length - 1; j++) {
      const bottom = levels[j], top = levels[j + 1], z = (bottom + top) / 2;
      const owner = covering.find(s => s.bottom < z && s.top > z);
      if (!owner) continue;
      const below = column[column.length - 1];
      if (below && below.top === bottom && sameWall(below.source, owner.source)) below.top = top;
      else column.push({ source: owner.source, from, to, bottom, top });
    }
    open = column.map(piece => {
      const before = open.find(p => p.to === from && p.bottom === piece.bottom && p.top === piece.top && sameWall(p.source, piece.source));
      if (before) { before.to = to; return before; }
      pieces.push(piece);
      return piece;
    });
  }
  return pieces;
}

const sameWall = (a: Source, b: Source): boolean => a === b || a.wallId !== null && a.wallId === b.wallId;

/** 升序去重；间距过小的点并入前一个。 */
function breakpoints(values: number[]): number[] {
  const result: number[] = [];
  for (const value of [...values].sort((a, b) => a - b))
    if (!result.length || value - result[result.length - 1] >= MIN_SIZE_MM) result.push(value);
  return result;
}

/** 线段 ab 位于多边形内的区间，以 0～1 表示。 */
function insideSpans({ polygon }: Solid, a: Point, b: Point): [number, number][] {
  const u = sub(b, a), ts = [0, 1];
  for (const ring of polygon.flat()) for (let i = 0; i < ring.length; i++) {
    const next = ring[(i + 1) % ring.length], p = { x: ring[i][0], y: ring[i][1] }, v = sub({ x: next[0], y: next[1] }, p);
    const den = cross(u, v);
    if (Math.abs(den) < 1e-9) continue;
    const t = cross(sub(p, a), v) / den, s = cross(sub(p, a), u) / den;
    if (t > 0 && t < 1 && s >= -1e-9 && s <= 1 + 1e-9) ts.push(t);
  }
  ts.sort((x, y) => x - y);
  const spans: [number, number][] = [];
  for (let i = 0; i < ts.length - 1; i++) {
    if (ts[i + 1] <= ts[i] || !contains(polygon, lerp(a, b, (ts[i] + ts[i + 1]) / 2))) continue;
    const last = spans[spans.length - 1];
    if (last && last[1] === ts[i]) last[1] = ts[i + 1];
    else spans.push([ts[i], ts[i + 1]]);
  }
  return spans;
}
