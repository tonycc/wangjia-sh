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
  if (Array.isArray(value)) {
    const x = getNumber(value[0]);
    const y = getNumber(value[1]);
    return x === null || y === null ? null : { x, y };
  }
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

function toOpeningCurves(opening: Record<string, unknown>): Record<string, unknown>[] {
  const curves: Record<string, unknown>[] = [];
  for (const segmentInfo of getRecordList(opening.segmentInfos)) {
    const curve3d = getRecord(segmentInfo.curve3d);
    curves.push(...getRecordList(curve3d?.curves));
    if (curve3d?.p0 && curve3d.p1) {
      curves.push(curve3d);
    }
    const curve = getRecord(segmentInfo.curve);
    if (curve) {
      curves.push(curve);
    }
  }
  return curves;
}

export function toOpeningPoints(opening: Record<string, unknown>): Point2D[] {
  const explicit = getRecordList(opening.plan_span)
    .map((point) => toPoint(point))
    .filter((point): point is Point2D => point !== null);
  if (explicit.length >= 2) {
    return explicit.slice(0, 2);
  }

  const start = toPoint(opening.start);
  const end = toPoint(opening.end);
  if (start && end) {
    return [start, end];
  }

  const location = getRecord(opening.location);
  const locationStart = toPoint(location?.p0);
  const locationEnd = toPoint(location?.p1);
  if (locationStart && locationEnd) {
    return [locationStart, locationEnd];
  }

  const points: Point2D[] = [];
  for (const curve of toOpeningCurves(opening)) {
    for (const point of toCurvePoints(curve)) {
      pushPoint(points, point);
    }
  }
  return points;
}

export type CanonicalOpeningKind = "door" | "window" | "opening";

export function toOpeningKind(
  opening: Record<string, unknown>,
): CanonicalOpeningKind {
  const canonical = getString(opening.opening_kind).toLowerCase();
  if (canonical === "door" || canonical === "window" || canonical === "opening") {
    return canonical;
  }
  const raw = [
    getString(opening.type),
    getString(opening.tp),
    getString(opening.elementType),
  ].join(" ").toLowerCase();
  if (opening.windowType !== undefined || raw.includes("window") || raw.includes("窗")) {
    return "window";
  }
  if (opening.doorType !== undefined || raw.includes("door") || raw.includes("门")) {
    return "door";
  }
  return "opening";
}

export function toOpeningHostIds(opening: Record<string, unknown>): string[] {
  const ids = new Set<string>();
  const add = (value: unknown): void => {
    if (Array.isArray(value)) {
      value.forEach(add);
      return;
    }
    const record = getRecord(value);
    if (record) {
      add(record.id ?? record.hostId ?? record.wallId);
      return;
    }
    const id = typeof value === "number" ? String(value) : getString(value);
    if (id) {
      ids.add(id);
    }
  };
  add(opening.host_ids);
  add(opening.hostIds);
  add(opening.hostId);
  add(opening.wallId);
  for (const segmentInfo of getRecordList(opening.segmentInfos)) {
    add(segmentInfo.hosts);
    add(segmentInfo.hostId);
    add(segmentInfo.wallId);
  }
  return [...ids];
}

export function toOpeningVerticalRange(
  opening: Record<string, unknown>,
): { bottom: number; top: number } {
  const explicitBottom = getNumber(opening.sill_mm);
  const explicitTop = getNumber(opening.head_mm);
  if (
    explicitBottom !== null
    && explicitTop !== null
    && explicitBottom >= 0
    && explicitTop > explicitBottom
  ) {
    return { bottom: explicitBottom, top: explicitTop };
  }

  let bottom = Number.POSITIVE_INFINITY;
  let top = Number.NEGATIVE_INFINITY;
  for (const curve of toOpeningCurves(opening)) {
    for (const key of ["p0", "p1"]) {
      const z = getNumber(getRecord(curve[key])?.z);
      if (z !== null) {
        bottom = Math.min(bottom, z);
        top = Math.max(top, z);
      }
    }
  }
  if (Number.isFinite(bottom) && top - bottom >= 100) {
    return { bottom: Math.max(0, bottom), top };
  }
  return toOpeningKind(opening) === "window"
    ? { bottom: 900, top: 2200 }
    : { bottom: 0, top: 2100 };
}

export function toInterval(record: Record<string, unknown>): { bottom: number; top: number } {
  const interval = getRecord(record.interval);
  const bottom = Math.max(0, getNumber(interval?.s) ?? 0);
  const top = Math.max(bottom, getNumber(interval?.e) ?? 0);
  return { bottom, top };
}
