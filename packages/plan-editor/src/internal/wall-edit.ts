import {
  anchor as computeAnchor,
  area,
  contains,
  distance,
  lerp,
  projection,
  segmentDistance,
} from "./geometry";
import { clone, type Document, type Point, type Wall } from "./model";
import { allocator, floors, normalize, type Issue } from "./topology";

export type WallStructure = Wall["structure"];

export interface WallSnapResult {
  point: Point;
  kind: "node" | "wall" | "ortho" | "grid";
  targetId?: string;
}

export interface WallAddOptions {
  thickness?: number;
  structure?: WallStructure;
  bottom?: number;
  top?: number;
}

export interface WallUpdatePatch {
  thickness?: number;
  structure?: WallStructure;
  bottom?: number;
  top?: number;
}

export interface WallMutationResult {
  document: Document;
  wallId: string;
  issues: Issue[];
}

export interface WallRemovalResult {
  document: Document;
  removedOpeningIds: string[];
  issues: Issue[];
}

const MIN_WALL_LENGTH_MM = 100;
const MIN_WALL_THICKNESS_MM = 50;
const MAX_WALL_THICKNESS_MM = 1000;
const DEFAULT_WALL_THICKNESS_MM = 120;
const DEFAULT_WALL_TOP_MM = 2800;
const MIN_NEW_ROOM_AREA_MM2 = 100_000; // 0.1 m²，过滤墙角缝隙噪点
const NODE_SNAP_MM = 120;
const WALL_SNAP_MM = 120;
const ORTHO_SNAP_DEG = 8;
const GRID_STEP_MM = 50;

function roundGrid(value: number, step = GRID_STEP_MM): number {
  return Math.round(value / step) * step;
}

function clampThickness(value: number): number {
  return Math.max(MIN_WALL_THICKNESS_MM, Math.min(MAX_WALL_THICKNESS_MM, Math.round(value)));
}

/** 画墙指针吸附：已有节点 > 已有墙面垂足 > 相对起点正交锁角 > 50mm 网格。 */
export function snapWallPoint(
  document: Document,
  raw: Point,
  anchor?: Point,
): WallSnapResult {
  let bestNode: { id: string; point: Point; dist: number } | null = null;
  for (const [id, node] of Object.entries(document.nodes)) {
    const dist = distance(raw, node);
    if (dist <= NODE_SNAP_MM && (!bestNode || dist < bestNode.dist)) {
      bestNode = { id, point: { x: node.x, y: node.y }, dist };
    }
  }
  if (bestNode) {
    return { point: bestNode.point, kind: "node", targetId: bestNode.id };
  }

  let bestWall: { id: string; point: Point; dist: number } | null = null;
  for (const [id, wall] of Object.entries(document.walls)) {
    const a = document.nodes[wall.a];
    const b = document.nodes[wall.b];
    if (!a || !b) continue;
    const t = projection(raw, a, b);
    if (t < 0 || t > 1) continue;
    const projected = lerp(a, b, t);
    const dist = distance(raw, projected);
    if (dist <= WALL_SNAP_MM && (!bestWall || dist < bestWall.dist)) {
      bestWall = {
        id,
        point: { x: Math.round(projected.x), y: Math.round(projected.y) },
        dist,
      };
    }
  }
  if (bestWall) {
    return { point: bestWall.point, kind: "wall", targetId: bestWall.id };
  }

  if (anchor && distance(anchor, raw) >= GRID_STEP_MM) {
    const dx = raw.x - anchor.x;
    const dy = raw.y - anchor.y;
    const angleDeg = (Math.abs(Math.atan2(Math.abs(dy), Math.abs(dx))) * 180) / Math.PI;
    if (angleDeg <= ORTHO_SNAP_DEG) {
      return { point: { x: roundGrid(raw.x), y: Math.round(anchor.y) }, kind: "ortho" };
    }
    if (90 - angleDeg <= ORTHO_SNAP_DEG) {
      return { point: { x: Math.round(anchor.x), y: roundGrid(raw.y) }, kind: "ortho" };
    }
  }

  return {
    point: { x: roundGrid(raw.x), y: roundGrid(raw.y) },
    kind: "grid",
  };
}

/** 命中检测：返回给定世界坐标最近的墙体 ID（实体墙优先于近距虚拟线）。 */
export function wallAt(document: Document, point: Point, toleranceMm = 140): string | null {
  let best: { id: string; dist: number; virtual: boolean } | null = null;
  for (const [id, wall] of Object.entries(document.walls)) {
    const a = document.nodes[wall.a];
    const b = document.nodes[wall.b];
    if (!a || !b) continue;
    const isVirtual = wall.structure === "virtual";
    const radius = isVirtual ? toleranceMm : Math.max(wall.thickness / 2, toleranceMm);
    const dist = segmentDistance(point, a, b);
    if (dist > radius) continue;
    if (!best) {
      best = { id, dist, virtual: isVirtual };
      continue;
    }
    if (best.virtual && !isVirtual && dist <= best.dist + 20) {
      best = { id, dist, virtual: false };
    } else if (best.virtual === isVirtual && dist < best.dist) {
      best = { id, dist, virtual: isVirtual };
    } else if (!best.virtual && isVirtual && dist + 20 < best.dist) {
      best = { id, dist, virtual: true };
    }
  }
  return best?.id ?? null;
}

/** 墙体拓扑变更后，根据新闭合净地面同步房间锚点：保留已有房间、清理多余锚点、为新围合区域创建默认房间。 */
export function reconcileRooms(
  document: Document,
  previousRooms: Document["rooms"],
): void {
  const polys = floors(document);
  if (polys.length === 0) return;

  const nextId = allocator(document);
  const nextRooms: Document["rooms"] = {};
  const usedOldIds = new Set<string>();
  const sortedOld = Object.entries(previousRooms).sort(([a], [b]) => a.localeCompare(b));

  for (const poly of polys) {
    const matched = sortedOld.find(
      ([id, room]) => !usedOldIds.has(id) && contains(poly, room.anchor),
    );
    if (matched) {
      const [id, room] = matched;
      usedOldIds.add(id);
      nextRooms[id] = clone(room);
      continue;
    }
    if (area(poly) < MIN_NEW_ROOM_AREA_MM2) continue;
    let roomAnchor: Point;
    try {
      roomAnchor = computeAnchor(poly);
    } catch {
      continue;
    }
    const createdId = nextId("room-edit");
    nextRooms[createdId] = {
      type: "unknown",
      name: "新建空间",
      floorMaterialId: "floor-wood-1",
      floorElevation: 0,
      ceilingHeight: DEFAULT_WALL_TOP_MM,
      anchor: roomAnchor,
    };
  }

  if (Object.keys(nextRooms).length > 0) {
    document.rooms = nextRooms;
  }
}

function locateWallNearMidpoint(document: Document, mid: Point, fallbackId: string): string {
  if (document.walls[fallbackId]) return fallbackId;
  let best: { id: string; dist: number } | null = null;
  for (const [id, wall] of Object.entries(document.walls)) {
    const a = document.nodes[wall.a];
    const b = document.nodes[wall.b];
    if (!a || !b) continue;
    const dist = segmentDistance(mid, a, b);
    if (dist <= 25 && (!best || dist < best.dist)) {
      best = { id, dist };
    }
  }
  return best?.id ?? Object.keys(document.walls)[0] ?? fallbackId;
}

/** 在文档中新增一段墙体并执行拓扑规范化与房间锚点自愈。 */
export function addWallToDocument(
  document: Document,
  a: Point,
  b: Point,
  options?: WallAddOptions,
): WallMutationResult | null {
  if (
    !Number.isFinite(a.x) || !Number.isFinite(a.y)
    || !Number.isFinite(b.x) || !Number.isFinite(b.y)
  ) {
    return null;
  }
  if (distance(a, b) < MIN_WALL_LENGTH_MM) return null;

  const structure: WallStructure = options?.structure ?? "partition";
  const thickness = structure === "virtual"
    ? 0
    : clampThickness(options?.thickness ?? DEFAULT_WALL_THICKNESS_MM);
  const bottom = Math.round(options?.bottom ?? 0);
  const top = Math.round(options?.top ?? DEFAULT_WALL_TOP_MM);
  if (!Number.isFinite(bottom) || !Number.isFinite(top) || top <= bottom) return null;

  const next = clone(document);
  const alloc = allocator(next);
  const startId = alloc("node");
  const endId = alloc("node");
  const wallId = alloc("wall");
  next.nodes[startId] = { x: Math.round(a.x), y: Math.round(a.y) };
  next.nodes[endId] = { x: Math.round(b.x), y: Math.round(b.y) };
  next.walls[wallId] = {
    a: startId,
    b: endId,
    thickness,
    bottom,
    top,
    structure,
  };

  const issues: Issue[] = [];
  const normalized = normalize(next, issues, true);
  reconcileRooms(normalized, document.rooms);
  const mid: Point = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
  return {
    document: normalized,
    wallId: locateWallNearMidpoint(normalized, mid, wallId),
    issues,
  };
}

/** 更新指定墙体的厚度、类型或标高，并同步规范化拓扑与房间。 */
export function updateWallInDocument(
  document: Document,
  wallId: string,
  patch: WallUpdatePatch,
): WallMutationResult | null {
  const existing = document.walls[wallId];
  if (!existing) return null;
  const nodeA = document.nodes[existing.a];
  const nodeB = document.nodes[existing.b];
  if (!nodeA || !nodeB) return null;

  const nextStructure: WallStructure = patch.structure ?? existing.structure;
  let nextThickness: number;
  if (nextStructure === "virtual") {
    nextThickness = 0;
  } else if (patch.thickness !== undefined && Number.isFinite(patch.thickness)) {
    nextThickness = clampThickness(patch.thickness);
  } else if (existing.thickness > 0) {
    nextThickness = clampThickness(existing.thickness);
  } else {
    nextThickness = DEFAULT_WALL_THICKNESS_MM;
  }

  const nextBottom = patch.bottom !== undefined && Number.isFinite(patch.bottom)
    ? Math.round(patch.bottom)
    : existing.bottom;
  const nextTop = patch.top !== undefined && Number.isFinite(patch.top)
    ? Math.round(patch.top)
    : existing.top;
  if (nextTop <= nextBottom) return null;

  const next = clone(document);
  next.walls[wallId] = {
    ...existing,
    structure: nextStructure,
    thickness: nextThickness,
    bottom: nextBottom,
    top: nextTop,
  };

  // 若墙体变为虚拟分区线，清理附着其上的实体洞口，避免悬空洞口。
  if (nextStructure === "virtual") {
    for (const [oid, opening] of Object.entries(next.openings)) {
      if (opening.wallId === wallId) delete next.openings[oid];
    }
  }

  const issues: Issue[] = [];
  const normalized = normalize(next, issues, true);
  reconcileRooms(normalized, document.rooms);
  const mid: Point = { x: (nodeA.x + nodeB.x) / 2, y: (nodeA.y + nodeB.y) / 2 };
  return {
    document: normalized,
    wallId: locateWallNearMidpoint(normalized, mid, wallId),
    issues,
  };
}

/** 删除指定墙体，级联清理附着洞口并规范化拓扑与合并房间。 */
export function removeWallFromDocument(
  document: Document,
  wallId: string,
): WallRemovalResult | null {
  if (!document.walls[wallId]) return null;
  const next = clone(document);
  delete next.walls[wallId];

  const removedOpeningIds: string[] = [];
  for (const [oid, opening] of Object.entries(next.openings)) {
    if (opening.wallId === wallId) {
      delete next.openings[oid];
      removedOpeningIds.push(oid);
    }
  }

  const issues: Issue[] = [];
  const normalized = normalize(next, issues, true);
  reconcileRooms(normalized, document.rooms);
  return {
    document: normalized,
    removedOpeningIds,
    issues,
  };
}
