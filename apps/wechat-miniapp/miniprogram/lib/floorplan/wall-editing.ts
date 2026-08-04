import type {
  StructureSnapshot,
  WallEditOperation,
} from "../../services/api";
import type { Point2D } from "./geometry";
import { pointsEqual, polygonArea } from "./geometry";
import {
  getRecord,
  getRecordList,
  getString,
  toOpeningHostIds,
  toOpeningPoints,
  toRoomPoints,
  toWallPoints,
} from "./parse";

const MIN_ROOM_AREA_MM2 = 500_000;
const POINT_EPSILON_MM = 0.01;

type DraftEditResult = {
  changedRoomIds: string[];
  removedOpeningIds: string[];
  removedRoomIds: string[];
  snapshot: StructureSnapshot;
};

export class WallDraftError extends Error {
  code: string;

  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

function cloneSnapshot(snapshot: StructureSnapshot): StructureSnapshot {
  return JSON.parse(JSON.stringify(snapshot)) as StructureSnapshot;
}

function roomId(room: Record<string, unknown>): string {
  return getString(room.roomId) || getString(room.id);
}

function wallId(wall: Record<string, unknown>): string {
  return getString(wall.wallId) || getString(wall.id);
}

function openingId(opening: Record<string, unknown>): string {
  return getString(opening.holeId) || getString(opening.id);
}

function roomPoints(room: Record<string, unknown>): Point2D[] {
  const points = toRoomPoints(room);
  if (points.length > 1 && samePoint(points[0], points[points.length - 1])) {
    return points.slice(0, -1);
  }
  return points;
}

function pointRecord(point: Point2D): Record<string, number> {
  return { x: point.x, y: point.y };
}

function samePoint(left: Point2D, right: Point2D): boolean {
  return Math.abs(left.x - right.x) <= POINT_EPSILON_MM
    && Math.abs(left.y - right.y) <= POINT_EPSILON_MM;
}

function replacePoint(
  point: Point2D,
  replacements: Array<{ from: Point2D; to: Point2D }>,
): Point2D {
  return replacements.find((item) => samePoint(item.from, point))?.to ?? point;
}

function setWallPoints(
  wall: Record<string, unknown>,
  start: Point2D,
  end: Point2D,
): void {
  wall.start = [start.x, start.y];
  wall.end = [end.x, end.y];
  const location = getRecord(wall.location) ?? { tp: "LS2" };
  location.p0 = pointRecord(start);
  location.p1 = pointRecord(end);
  wall.location = location;
}

function setRoomPoints(room: Record<string, unknown>, points: Point2D[]): void {
  room.roomContour = {
    curves: points.map((start, index) => ({
      p0: pointRecord(start),
      p1: pointRecord(points[(index + 1) % points.length]),
      tp: "LS2",
    })),
  };
  room.area = Math.abs(polygonArea(points)) / 1_000_000;
}

function translateOpening(
  opening: Record<string, unknown>,
  delta: Point2D,
): void {
  const points = toOpeningPoints(opening);
  if (points.length < 2) {
    throw new WallDraftError("OPENING_GEOMETRY_INVALID", "门窗数据不完整，无法移动该墙体");
  }
  const start = { x: points[0].x + delta.x, y: points[0].y + delta.y };
  const end = { x: points[1].x + delta.x, y: points[1].y + delta.y };
  opening.start = [start.x, start.y];
  opening.end = [end.x, end.y];
  opening.plan_span = [pointRecord(start), pointRecord(end)];
  const location = getRecord(opening.location);
  if (location) {
    location.p0 = pointRecord(start);
    location.p1 = pointRecord(end);
  }
}

function orientation(a: Point2D, b: Point2D, c: Point2D): number {
  return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
}

function properSegmentsIntersect(
  a: Point2D,
  b: Point2D,
  c: Point2D,
  d: Point2D,
): boolean {
  return orientation(a, b, c) * orientation(a, b, d) < -POINT_EPSILON_MM
    && orientation(c, d, a) * orientation(c, d, b) < -POINT_EPSILON_MM;
}

function pointOnSegment(point: Point2D, start: Point2D, end: Point2D): boolean {
  if (Math.abs(orientation(start, end, point)) > POINT_EPSILON_MM) {
    return false;
  }
  return point.x >= Math.min(start.x, end.x) - POINT_EPSILON_MM
    && point.x <= Math.max(start.x, end.x) + POINT_EPSILON_MM
    && point.y >= Math.min(start.y, end.y) - POINT_EPSILON_MM
    && point.y <= Math.max(start.y, end.y) + POINT_EPSILON_MM;
}

function pointInPolygonStrict(point: Point2D, polygon: Point2D[]): boolean {
  if (polygon.some((start, index) =>
    pointOnSegment(point, start, polygon[(index + 1) % polygon.length]))) {
    return false;
  }
  let inside = false;
  for (
    let index = 0, previous = polygon.length - 1;
    index < polygon.length;
    previous = index, index += 1
  ) {
    const current = polygon[index];
    const last = polygon[previous];
    if (
      current.y > point.y !== last.y > point.y
      && point.x < ((last.x - current.x) * (point.y - current.y)) / (last.y - current.y) + current.x
    ) {
      inside = !inside;
    }
  }
  return inside;
}

function polygonsOverlap(first: Point2D[], second: Point2D[]): boolean {
  for (let firstIndex = 0; firstIndex < first.length; firstIndex += 1) {
    for (let secondIndex = 0; secondIndex < second.length; secondIndex += 1) {
      if (properSegmentsIntersect(
        first[firstIndex],
        first[(firstIndex + 1) % first.length],
        second[secondIndex],
        second[(secondIndex + 1) % second.length],
      )) {
        return true;
      }
    }
  }
  const candidates = (polygon: Point2D[]): Point2D[] => [
    ...polygon,
    ...polygon.map((start, index) => {
      const end = polygon[(index + 1) % polygon.length];
      return { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 };
    }),
  ];
  return candidates(first).some((point) => pointInPolygonStrict(point, second))
    || candidates(second).some((point) => pointInPolygonStrict(point, first));
}

function polygonSelfIntersects(points: Point2D[]): boolean {
  for (let first = 0; first < points.length; first += 1) {
    const firstEnd = (first + 1) % points.length;
    for (let second = first + 1; second < points.length; second += 1) {
      const secondEnd = (second + 1) % points.length;
      if (first === second || firstEnd === second || secondEnd === first) {
        continue;
      }
      if (properSegmentsIntersect(
        points[first],
        points[firstEnd],
        points[second],
        points[secondEnd],
      )) {
        return true;
      }
    }
  }
  return false;
}

function validateRooms(snapshot: StructureSnapshot): void {
  const roomPolygons: Point2D[][] = [];
  for (const room of getRecordList(snapshot.rooms)) {
    const points = roomPoints(room);
    if (points.length < 3 || polygonSelfIntersects(points)) {
      throw new WallDraftError("ROOM_SELF_INTERSECTION", "移动后空间边界发生交叉");
    }
    if (Math.abs(polygonArea(points)) < MIN_ROOM_AREA_MM2) {
      throw new WallDraftError("ROOM_AREA_TOO_SMALL", "移动后空间面积过小");
    }
    roomPolygons.push(points);
  }
  for (let index = 0; index < roomPolygons.length; index += 1) {
    for (const other of roomPolygons.slice(index + 1)) {
      if (polygonsOverlap(roomPolygons[index], other)) {
        throw new WallDraftError("ROOM_OVERLAP", "移动后空间发生重叠");
      }
    }
  }
}

function wallById(snapshot: StructureSnapshot, targetWallId: string): Record<string, unknown> {
  const wall = getRecordList(snapshot.walls).find((item) => wallId(item) === targetWallId);
  if (!wall) {
    throw new WallDraftError("WALL_NOT_FOUND", "没有找到该墙体");
  }
  return wall;
}

export function projectWallMove(
  snapshot: StructureSnapshot,
  targetWallId: string,
  deltaX: number,
  deltaY: number,
): { deltaX: number; deltaY: number } {
  const points = toWallPoints(wallById(snapshot, targetWallId));
  if (points.length < 2) {
    throw new WallDraftError("WALL_GEOMETRY_INVALID", "墙体几何数据不完整");
  }
  const vectorX = points[1].x - points[0].x;
  const vectorY = points[1].y - points[0].y;
  const length = Math.hypot(vectorX, vectorY);
  if (length < 1) {
    throw new WallDraftError("WALL_GEOMETRY_INVALID", "墙体长度异常");
  }
  const normalX = -vectorY / length;
  const normalY = vectorX / length;
  const distance = deltaX * normalX + deltaY * normalY;
  const roundDelta = (value: number): number => {
    const rounded = Math.round(value * 10) / 10;
    return Math.abs(rounded) < 0.05 ? 0 : rounded;
  };
  return {
    deltaX: roundDelta(normalX * distance),
    deltaY: roundDelta(normalY * distance),
  };
}

function moveWall(
  snapshot: StructureSnapshot,
  operation: Extract<WallEditOperation, { type: "MOVE_WALL" }>,
): string[] {
  const wall = wallById(snapshot, operation.wall_id);
  const points = toWallPoints(wall);
  if (points.length < 2 || Math.hypot(operation.delta_x_mm, operation.delta_y_mm) < 1) {
    throw new WallDraftError("MOVE_VECTOR_INVALID", "请沿墙体垂直方向拖动一段距离");
  }
  const projected = projectWallMove(
    snapshot,
    operation.wall_id,
    operation.delta_x_mm,
    operation.delta_y_mm,
  );
  const start = points[0];
  const end = points[1];
  const newStart = { x: start.x + projected.deltaX, y: start.y + projected.deltaY };
  const newEnd = { x: end.x + projected.deltaX, y: end.y + projected.deltaY };
  const replacements = [
    { from: start, to: newStart },
    { from: end, to: newEnd },
  ];

  for (const candidate of getRecordList(snapshot.walls)) {
    const candidatePoints = toWallPoints(candidate);
    if (candidatePoints.length < 2) {
      continue;
    }
    const updatedStart = replacePoint(candidatePoints[0], replacements);
    const updatedEnd = replacePoint(candidatePoints[1], replacements);
    if (!pointsEqual(candidatePoints[0], updatedStart) || !pointsEqual(candidatePoints[1], updatedEnd)) {
      setWallPoints(candidate, updatedStart, updatedEnd);
    }
  }

  const changedRoomIds: string[] = [];
  for (const room of getRecordList(snapshot.rooms)) {
    const sourceRoomPoints = roomPoints(room);
    const updated = sourceRoomPoints.map((point) => replacePoint(point, replacements));
    if (updated.some((point, index) => !pointsEqual(point, sourceRoomPoints[index]))) {
      setRoomPoints(room, updated);
      changedRoomIds.push(roomId(room));
    }
  }

  for (const opening of getRecordList(snapshot.openings)) {
    if (toOpeningHostIds(opening).includes(operation.wall_id)) {
      translateOpening(opening, { x: projected.deltaX, y: projected.deltaY });
    }
  }
  validateRooms(snapshot);
  return changedRoomIds;
}

function edgeKey(start: Point2D, end: Point2D): string {
  const pointKey = (point: Point2D) => `${point.x.toFixed(3)},${point.y.toFixed(3)}`;
  return [pointKey(start), pointKey(end)].sort().join("|");
}

function mergePolygons(first: Point2D[], second: Point2D[]): Point2D[] {
  const edges = new Map<string, Array<[Point2D, Point2D]>>();
  for (const polygon of [first, second]) {
    polygon.forEach((start, index) => {
      const end = polygon[(index + 1) % polygon.length];
      const key = edgeKey(start, end);
      edges.set(key, [...(edges.get(key) ?? []), [start, end]]);
    });
  }
  const boundary = [...edges.values()].filter((items) => items.length === 1).map((items) => items[0]);
  if (![...edges.values()].some((items) => items.length === 2) || boundary.length < 3) {
    throw new WallDraftError("ROOM_MERGE_TOPOLOGY_INVALID", "两个空间无法安全合并");
  }

  const pointKey = (point: Point2D) => `${point.x.toFixed(3)},${point.y.toFixed(3)}`;
  const points = new Map<string, Point2D>();
  const adjacency = new Map<string, string[]>();
  for (const [start, end] of boundary) {
    const startKey = pointKey(start);
    const endKey = pointKey(end);
    points.set(startKey, start);
    points.set(endKey, end);
    adjacency.set(startKey, [...(adjacency.get(startKey) ?? []), endKey]);
    adjacency.set(endKey, [...(adjacency.get(endKey) ?? []), startKey]);
  }
  if ([...adjacency.values()].some((neighbours) => neighbours.length !== 2)) {
    throw new WallDraftError("ROOM_MERGE_TOPOLOGY_INVALID", "两个空间无法安全合并");
  }

  const origin = [...adjacency.keys()].sort()[0];
  const merged: Point2D[] = [];
  let previous = "";
  let current = origin;
  for (let index = 0; index < boundary.length; index += 1) {
    merged.push(points.get(current) as Point2D);
    const next = (adjacency.get(current) ?? []).sort().find((item) => item !== previous);
    if (!next) {
      break;
    }
    previous = current;
    current = next;
    if (current === origin) {
      break;
    }
  }
  if (merged.length !== boundary.length || polygonSelfIntersects(merged)) {
    throw new WallDraftError("ROOM_MERGE_TOPOLOGY_INVALID", "两个空间无法安全合并");
  }
  return merged;
}

function localMergedRoomId(firstId: string, secondId: string, targetWallId: string): string {
  const input = [...[firstId, secondId].sort(), targetWallId].join("|");
  let hash = 2166136261;
  for (const char of input) {
    hash ^= char.charCodeAt(0);
    hash = Math.imul(hash, 16777619);
  }
  return `merged-local-${(hash >>> 0).toString(16).padStart(8, "0")}`;
}

function deleteWall(
  snapshot: StructureSnapshot,
  operation: Extract<WallEditOperation, { type: "DELETE_WALL" }>,
): Omit<DraftEditResult, "snapshot"> {
  const wall = wallById(snapshot, operation.wall_id);
  const hosted = getRecordList(snapshot.openings).filter((opening) =>
    toOpeningHostIds(opening).includes(operation.wall_id));
  if (hosted.length > 0 && !operation.remove_hosted_openings) {
    throw new WallDraftError(
      "HOSTED_OPENING_CONFIRMATION_REQUIRED",
      "删除墙体前需要确认同步移除门窗",
    );
  }
  const adjacentIds = [wall.adjacent_room_ids, wall.adjacentRoomIds]
    .flatMap((value) => Array.isArray(value) ? value : [])
    .map(String);
  const adjacent = getRecordList(snapshot.rooms).filter((room) => adjacentIds.includes(roomId(room)));
  if (adjacent.length !== 2) {
    throw new WallDraftError("INVALID_ADJACENCY", "该墙体不是两个空间的共享边界");
  }
  const [first, second] = adjacent;
  const firstPoints = roomPoints(first);
  const secondPoints = roomPoints(second);
  const mergedPoints = mergePolygons(firstPoints, secondPoints);
  const inherited = Math.abs(polygonArea(firstPoints)) >= Math.abs(polygonArea(secondPoints))
    ? first
    : second;
  const merged = JSON.parse(JSON.stringify(inherited)) as Record<string, unknown>;
  const removedRoomIds = [roomId(first), roomId(second)];
  const mergedId = localMergedRoomId(removedRoomIds[0], removedRoomIds[1], operation.wall_id);
  merged.roomId = mergedId;
  if ("id" in merged) {
    merged.id = mergedId;
  }
  setRoomPoints(merged, mergedPoints);

  snapshot.rooms = getRecordList(snapshot.rooms).filter((room) => !adjacent.includes(room));
  snapshot.rooms.push(merged);
  snapshot.walls = getRecordList(snapshot.walls).filter((candidate) => candidate !== wall);
  for (const candidate of getRecordList(snapshot.walls)) {
    for (const key of ["adjacent_room_ids", "adjacentRoomIds"] as const) {
      const value = candidate[key];
      if (!Array.isArray(value)) {
        continue;
      }
      candidate[key] = [...new Set(value.map((id) =>
        removedRoomIds.includes(String(id)) ? mergedId : String(id)))];
    }
  }
  snapshot.openings = getRecordList(snapshot.openings).filter((opening) => !hosted.includes(opening));
  validateRooms(snapshot);
  return {
    changedRoomIds: [mergedId],
    removedOpeningIds: hosted.map(openingId),
    removedRoomIds,
  };
}

export function applyWallEditOperationsLocally(
  sourceSnapshot: StructureSnapshot,
  operations: readonly WallEditOperation[],
): DraftEditResult {
  const snapshot = cloneSnapshot(sourceSnapshot);
  const changedRoomIds: string[] = [];
  const removedRoomIds: string[] = [];
  const removedOpeningIds: string[] = [];
  for (const operation of operations) {
    if (operation.type === "MOVE_WALL") {
      changedRoomIds.push(...moveWall(snapshot, operation));
    } else {
      const result = deleteWall(snapshot, operation);
      changedRoomIds.push(...result.changedRoomIds);
      removedRoomIds.push(...result.removedRoomIds);
      removedOpeningIds.push(...result.removedOpeningIds);
    }
  }
  return {
    changedRoomIds: [...new Set(changedRoomIds)],
    removedOpeningIds: [...new Set(removedOpeningIds)],
    removedRoomIds: [...new Set(removedRoomIds)],
    snapshot,
  };
}

export function countHostedOpenings(
  snapshot: StructureSnapshot,
  targetWallId: string,
): number {
  return getRecordList(snapshot.openings).filter((opening) =>
    toOpeningHostIds(opening).includes(targetWallId)).length;
}
