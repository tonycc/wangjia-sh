import type { Point2D } from "./geometry";
import { pushPoint } from "./geometry";

const ARC_SEGMENT_COUNT = 18;

export function getString(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

export function getNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }

  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  return null;
}

export function getRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null ? value as Record<string, unknown> : null;
}

export function getArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

export function getRecordList(value: unknown): Record<string, unknown>[] {
  return getArray(value)
    .map((item) => getRecord(item))
    .filter((item): item is Record<string, unknown> => item !== null);
}

export function toPoint(value: unknown): Point2D | null {
  const point = getRecord(value);

  if (!point) {
    return null;
  }

  const x = getNumber(point.x);
  const y = getNumber(point.y);
  return x === null || y === null ? null : { x, y };
}

function toArcPoints(curve: Record<string, unknown>): Point2D[] {
  const circle = getRecord(curve.circle);
  const center = toPoint(circle?.c);
  const radius = getNumber(circle?.r);
  const start = getNumber(curve.s);
  let end = getNumber(curve.e);

  if (!center || radius === null || start === null || end === null || radius <= 0) {
    return [];
  }

  if (end < start) {
    end += Math.PI * 2;
  }

  const points: Point2D[] = [];
  for (let index = 0; index <= ARC_SEGMENT_COUNT; index += 1) {
    const angle = start + ((end - start) * index) / ARC_SEGMENT_COUNT;
    points.push({
      x: center.x + radius * Math.cos(angle),
      y: center.y + radius * Math.sin(angle),
    });
  }
  return points;
}

export function toCurvePoints(curveValue: unknown): Point2D[] {
  const curve = getRecord(curveValue);

  if (!curve) {
    return [];
  }

  const curveType = getString(curve.tp);
  if (curveType === "ARC2") {
    return toArcPoints(curve);
  }

  const p0 = toPoint(curve.p0);
  const p1 = toPoint(curve.p1);
  return [p0, p1].filter((point): point is Point2D => point !== null);
}

function toCurveLoopPoints(loopValue: unknown): Point2D[] {
  const loop = getRecord(loopValue);
  const points: Point2D[] = [];

  if (!loop) {
    return points;
  }

  for (const curveValue of getArray(loop.curves)) {
    for (const point of toCurvePoints(curveValue)) {
      pushPoint(points, point);
    }
  }

  return points;
}

export function toRoomPoints(room: Record<string, unknown>): Point2D[] {
  return toCurveLoopPoints(room.roomContour);
}

export function toWallPoints(wall: Record<string, unknown>): Point2D[] {
  return toCurvePoints(wall.location);
}

export function toStructureElementPoints(element: Record<string, unknown>): Point2D[] {
  return toCurveLoopPoints(element.geomLoop2d);
}

export function toOpeningPoints(opening: Record<string, unknown>): Point2D[] {
  const points: Point2D[] = [];

  for (const segmentInfo of getRecordList(opening.segmentInfos)) {
    const curve3d = getRecord(segmentInfo.curve3d);
    for (const curveValue of getArray(curve3d?.curves)) {
      for (const point of toCurvePoints(curveValue)) {
        pushPoint(points, point);
      }
    }
  }

  return points;
}

export function toInterval(record: Record<string, unknown>): { bottom: number; top: number } {
  const interval = getRecord(record.interval);
  const bottom = Math.max(0, getNumber(interval?.s) ?? 0);
  const top = Math.max(bottom, getNumber(interval?.e) ?? 0);
  return { bottom, top };
}
