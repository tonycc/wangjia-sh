import { add, bounds, contains, cross, difference, distance, dot, lerp, mul, normal, sub, unit, wallPolygon, type MultiPolygon } from "./geometry";
import { wallMaterialById, wallMaterialOf } from "./materials";
import type { Document, Point } from "./model";
import { elementSolid, isConcealedRegion, regions as computeRegions, wallLayers, type Region, type Solid } from "./projection";
import { faces } from "./topology";
import { RECESS_TYPE } from "./window-recess";

// 在墙体表面以内取样，避开边界上的数值误差。
const DEPTH_MM = 2;
// 更窄的碎片来自坐标取整，不生成。
const MIN_SIZE_MM = 1;
const SAME_POINT_MM = 0.1;
const CONNECTED_NORMAL_DOT = 0.99;
const CONNECTED_PLANE_TOLERANCE_MM = 20;
const CONNECTED_GAP_MM = 20;
const REMAP_PLANE_TOLERANCE_MM = 30;
const REMAP_MIN_OVERLAP_MM = 10;

export type WallFaceSide = "left" | "right";

export function wallFaceKey(wallId: string, side: WallFaceSide): string {
  return `${wallId}:${side}`;
}

export function parseWallFaceKey(key: string): { wallId: string; side: WallFaceSide } | null {
  if (key.endsWith(":left")) return { wallId: key.slice(0, -5), side: "left" };
  if (key.endsWith(":right")) return { wallId: key.slice(0, -6), side: "right" };
  return null;
}

/** 计算指向房间内的法线位于墙体 a -> b 的哪一侧。 */
export function wallSideForInward(document: Document, wallId: string, inward: Point): WallFaceSide | null {
  const wall = document.walls[wallId];
  const a = wall && document.nodes[wall.a];
  const b = wall && document.nodes[wall.b];
  if (!wall || !a || !b || distance(a, b) < MIN_SIZE_MM) return null;
  return dot(inward, normal(unit(sub(b, a)))) >= 0 ? "left" : "right";
}

/** 房间内一块竖直的矩形墙面，已扣除门窗。 */
export interface WallFinish {
  /** 附属飘窗归入所属房间。 */
  roomId: string;
  /** 所在墙体；柱子为 null。 */
  wallId: string | null;
  /** 位于墙体 a -> b 的哪一侧；柱子为 null。 */
  side: WallFaceSide | null;
  /** 单面墙标识 "{wallId}:{side}"；柱子为 null。 */
  faceKey: string | null;
  /** 单面墙覆盖材质；未单独设置或不认识时为 null。 */
  overrideMaterialId: string | null;
  /** 最终生效材质（单面优先于整间房）；未设置或不认识时为 null。 */
  materialId: string | null;
  start: Point;
  end: Point;
  /** 指向房间内的法线。 */
  inward: Point;
  bottom: number;
  top: number;
}

interface Obstacle extends Solid { box: ReturnType<typeof bounds> }
interface Source extends Obstacle { wallId: string | null; along: Point | null }
interface Piece { source: Source; from: number; to: number; bottom: number; top: number }

/** 列出每个房间的全部墙面；梁、虚拟分区和隐藏的附属凹位不产生墙面。 */
export function wallFinishes(document: Document, regions: Region[]): WallFinish[] {
  const sources: Source[] = [], obstacles: Obstacle[] = [];
  const collect = (solid: Solid, wallId: string | null, along: Point | null) => {
    if (solid.polygon.length) sources.push({ ...solid, wallId, along, box: bounds(solid.polygon) });
  };
  for (const [id, wall] of Object.entries(document.walls)) {
    if (wall.structure === "virtual") continue;
    const a = document.nodes[wall.a], b = document.nodes[wall.b], along = unit(sub(b, a));
    for (const layer of wallLayers(document, id)) collect(layer, id, along);
    // 用整段墙占位，门窗洞口的内侧因此不算墙面。
    const polygon = wallPolygon(a, b, wall.thickness);
    obstacles.push({ polygon, box: bounds(polygon), bottom: wall.bottom, top: wall.top });
  }
  for (const [id, element] of Object.entries(document.structuralElements)) {
    const solid = element.kind === "pillar" ? elementSolid(document, id, regions) : null;
    if (!solid) continue;
    collect(solid, null, null);
    obstacles.push({ ...solid, box: bounds(solid.polygon) });
  }

  const enclosures = faces(document), finishes: WallFinish[] = [];
  for (const region of regions) {
    if (isConcealedRegion(region)) continue;
    const roomId = region.room.type === RECESS_TYPE && region.parentRoomId ? region.parentRoomId : region.id;
    const room = document.rooms[roomId];
    const enclosure = enclosures.find(face => contains(face, region.room.anchor));
    if (!room || !enclosure) continue;
    const roomMaterialId = wallMaterialOf(room)?.id ?? null;
    const faceOverrides = room.wallFaceMaterials ?? null;
    const own: WallFinish[] = [];
    for (const { outline, bottom, top } of outlines(enclosure, obstacles, region.room.floorElevation ?? 0))
      for (const ring of outline.flat()) for (let i = 0; i < ring.length; i++) {
        const next = ring[(i + 1) % ring.length];
        const start = { x: ring[i][0], y: ring[i][1] }, end = { x: next[0], y: next[1] };
        const length = distance(start, end);
        if (length < MIN_SIZE_MM) continue;
        // 轮廓外环逆时针、内环顺时针，房间始终在左侧；零宽度的折返边因此不会重复生成墙面。
        const along = unit(sub(end, start)), inward = normal(along);
        const shift = mul(inward, -DEPTH_MM);
        for (const piece of edgePieces(sources, add(start, shift), add(end, shift), along, length, bottom, top)) {
          const from = add(start, mul(along, piece.from)), to = add(start, mul(along, piece.to)), { wallId } = piece.source;
          const side = wallId ? wallSideForInward(document, wallId, inward) : null;
          const faceKey = wallId && side ? wallFaceKey(wallId, side) : null;
          const overrideMaterialId = faceKey ? (wallMaterialById(faceOverrides?.[faceKey])?.id ?? null) : null;
          const materialId = overrideMaterialId ?? roomMaterialId;
          const below = own.find(f => f.wallId === wallId && f.side === side && f.top === piece.bottom && distance(f.start, from) < SAME_POINT_MM && distance(f.end, to) < SAME_POINT_MM);
          if (below) below.top = piece.top;
          else own.push({ roomId, wallId, side, faceKey, overrideMaterialId, materialId, inward, start: from, end: to, bottom: piece.bottom, top: piece.top });
        }
      }
    finishes.push(...own);
  }
  return finishes;
}

/** 找出同一房间内与目标墙面共线且连续相接的所有单面墙键（例如背面有 T 字墙拆分的同一面背景墙）。 */
export function connectedWallFaceKeys(
  finishes: readonly WallFinish[],
  target: Pick<WallFinish, "roomId" | "wallId" | "faceKey" | "inward" | "start" | "end">,
): string[] {
  if (!target.faceKey) return [];
  const axis = { x: target.inward.y, y: -target.inward.x };
  const targetPlane = dot(target.start, target.inward);
  const spanOf = (face: Pick<WallFinish, "start" | "end">): [number, number] => {
    const a = dot(face.start, axis);
    const b = dot(face.end, axis);
    return a <= b ? [a, b] : [b, a];
  };
  const candidates = finishes
    .filter((face) => face.roomId === target.roomId && face.faceKey !== null
      && dot(face.inward, target.inward) >= CONNECTED_NORMAL_DOT
      && Math.abs(dot(face.start, target.inward) - targetPlane) <= CONNECTED_PLANE_TOLERANCE_MM)
    .map((face) => ({ faceKey: face.faceKey!, span: spanOf(face) }))
    .sort((a, b) => a.span[0] - b.span[0]);

  const targetSpan = spanOf(target);
  const groups: { min: number; max: number; keys: Set<string> }[] = [];
  for (const item of candidates) {
    const last = groups[groups.length - 1];
    if (last && item.span[0] <= last.max + CONNECTED_GAP_MM) {
      last.max = Math.max(last.max, item.span[1]);
      last.keys.add(item.faceKey);
    } else {
      groups.push({ min: item.span[0], max: item.span[1], keys: new Set([item.faceKey]) });
    }
  }
  const hit = groups.find((group) => targetSpan[1] >= group.min - CONNECTED_GAP_MM && targetSpan[0] <= group.max + CONNECTED_GAP_MM);
  return hit ? [...hit.keys] : [target.faceKey];
}

interface OldWallFaceRecord {
  roomId: string;
  wallId: string;
  side: WallFaceSide;
  a: Point;
  b: Point;
  inward: Point;
  materialId: string | null;
}

function wallInward(document: Document, wallId: string, side: WallFaceSide): { a: Point; b: Point; inward: Point } | null {
  const wall = document.walls[wallId];
  const a = wall && document.nodes[wall.a];
  const b = wall && document.nodes[wall.b];
  if (!wall || !a || !b || distance(a, b) < MIN_SIZE_MM) return null;
  const left = normal(unit(sub(b, a)));
  return { a, b, inward: side === "left" ? left : mul(left, -1) };
}

/**
 * 改墙后重新映射各房间的单面墙材质：
 * 1. 未动墙或平移追踪到的墙按 ID 与法向精确继承；
 * 2. 被拆分、合并或拉伸的墙按同房间共线同法向重叠几何继承；
 * 3. 已拆除或不再属于该房间的无效键自动清理。
 */
export function remapWallFaceMaterials(
  before: Document,
  after: Document,
  movedWallIds?: ReadonlyMap<string, string>,
): void {
  const hasAny = Object.values(before.rooms).some(
    (room) => room.wallFaceMaterials && Object.keys(room.wallFaceMaterials).length > 0,
  );
  if (!hasAny) return;

  const recordsByRoom = new Map<string, OldWallFaceRecord[]>();
  for (const [roomId, room] of Object.entries(before.rooms)) {
    if (!room.wallFaceMaterials) continue;
    const records: OldWallFaceRecord[] = [];
    for (const [key, materialId] of Object.entries(room.wallFaceMaterials)) {
      const parsed = parseWallFaceKey(key);
      if (!parsed) continue;
      const geom = wallInward(before, parsed.wallId, parsed.side);
      if (!geom) continue;
      records.push({
        roomId,
        wallId: parsed.wallId,
        side: parsed.side,
        a: geom.a,
        b: geom.b,
        inward: geom.inward,
        materialId: materialId ?? null,
      });
    }
    if (records.length > 0) recordsByRoom.set(roomId, records);
  }

  const afterRegions = computeRegions(after);
  const afterFinishes = wallFinishes(after, afterRegions);
  const facesByRoom = new Map<string, Map<string, WallFinish>>();
  for (const finish of afterFinishes) {
    if (!finish.wallId || !finish.side || !finish.faceKey) continue;
    let map = facesByRoom.get(finish.roomId);
    if (!map) {
      map = new Map();
      facesByRoom.set(finish.roomId, map);
    }
    if (!map.has(finish.faceKey)) map.set(finish.faceKey, finish);
  }

  const reverseMoved = new Map<string, string>();
  if (movedWallIds) {
    for (const [oldId, newId] of movedWallIds) reverseMoved.set(newId, oldId);
  }

  for (const [roomId, room] of Object.entries(after.rooms)) {
    const records = recordsByRoom.get(roomId);
    const validFaces = facesByRoom.get(roomId);
    if (!records || !validFaces || validFaces.size === 0) {
      if (room.wallFaceMaterials) delete room.wallFaceMaterials;
      continue;
    }

    const mapped: Record<string, string | null> = {};
    for (const [faceKey, finish] of validFaces) {
      const wallId = finish.wallId!;
      const movedSourceId = reverseMoved.get(wallId);

      // 1. 优先匹配同一墙 ID（或平移映射的源墙 ID）且法向一致的旧记录
      const direct = records.find(
        (rec) => (rec.wallId === wallId || (movedSourceId !== undefined && rec.wallId === movedSourceId))
          && dot(rec.inward, finish.inward) >= CONNECTED_NORMAL_DOT,
      );
      if (direct) {
        mapped[faceKey] = direct.materialId;
        continue;
      }

      // 2. 几何回溯：同房间、同法向、共线且线段投影重叠最长者
      const newGeom = wallInward(after, wallId, finish.side!);
      if (!newGeom) continue;
      const axis = { x: finish.inward.y, y: -finish.inward.x };
      const newPlane = dot(newGeom.a, finish.inward);
      const [nMin, nMax] = [dot(newGeom.a, axis), dot(newGeom.b, axis)].sort((x, y) => x - y);

      let best: { materialId: string | null; overlap: number } | null = null;
      for (const rec of records) {
        if (dot(rec.inward, finish.inward) < CONNECTED_NORMAL_DOT) continue;
        if (Math.abs(dot(rec.a, finish.inward) - newPlane) > REMAP_PLANE_TOLERANCE_MM) continue;
        const [oMin, oMax] = [dot(rec.a, axis), dot(rec.b, axis)].sort((x, y) => x - y);
        const overlap = Math.min(nMax, oMax) - Math.max(nMin, oMin);
        if (overlap >= REMAP_MIN_OVERLAP_MM && (!best || overlap > best.overlap)) {
          best = { materialId: rec.materialId, overlap };
        }
      }
      if (best) mapped[faceKey] = best.materialId;
    }

    if (Object.keys(mapped).length > 0) room.wallFaceMaterials = mapped;
    else delete room.wallFaceMaterials;
  }
}

/**
 * 房间在不同高度的轮廓。矮墙和矮柱只在自身高度内占位，其上方露出后面更高的墙；
 * 矮墙两侧的房间以墙中线为界。
 */
function outlines(enclosure: MultiPolygon, obstacles: Obstacle[], floor: number): { outline: MultiPolygon; bottom: number; top: number }[] {
  const box = bounds(enclosure);
  const near = obstacles.filter(o => o.box.minX <= box.maxX && o.box.maxX >= box.minX && o.box.minY <= box.maxY && o.box.maxY >= box.minY);
  const levels = breakpoints([floor, ...near.flatMap(o => [o.bottom, o.top]).filter(z => z > floor)]);
  return levels.slice(0, -1).map((bottom, i) => {
    const top = levels[i + 1], middle = (bottom + top) / 2;
    const active = near.filter(o => o.bottom < middle && o.top > middle);
    return { outline: difference(enclosure, ...active.map(o => o.polygon)), bottom, top };
  });
}

/** 求线段 ab 落在各实体内的部分；多个实体重叠处只保留一个，同一实体相接的部分合并为矩形。 */
function edgePieces(sources: Source[], a: Point, b: Point, along: Point, length: number, floor: number, ceiling: number): Piece[] {
  const spans = sources.flatMap((source): Piece[] => {
    const { box } = source, bottom = Math.max(floor, source.bottom), top = Math.min(ceiling, source.top);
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
