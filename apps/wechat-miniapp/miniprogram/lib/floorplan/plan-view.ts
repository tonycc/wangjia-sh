import type { StructureSnapshot } from "../../services/api";
import type { GeometryBounds, Point2D } from "./geometry";
import { buildGeometryBounds, expandBounds, toBounds, toSegments } from "./geometry";
import {
  getNumber,
  getRecord,
  getRecordList,
  getString,
  toOpeningPoints,
  toRoomPoints,
  toStructureElementPoints,
  toWallPoints,
} from "./parse";

export type ConfirmRoom = {
  id: string;
  name: string;
  areaText: string;
  planStyleText: string;
  sortOrder: number;
  typeClass: string;
};

export type PlanLine = {
  id: string;
  kindClass: string;
  styleText: string;
};

export type PlanElement = {
  id: string;
  kindClass: string;
  styleText: string;
};

export type ConfirmStructure = {
  openingSegments: PlanLine[];
  rooms: ConfirmRoom[];
  structureElements: PlanElement[];
  wallSegments: PlanLine[];
};

export const PLAN_STAGE_HEIGHT = 880;
export const PLAN_STAGE_WIDTH = 704;

export function findRoom(rooms: ConfirmRoom[], roomId: string): ConfirmRoom | undefined {
  return rooms.find((room) => room.id === roomId);
}

export function toClassSuffix(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-zA-Z0-9-]/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

export function formatAreaText(area: number | null): string {
  return area === null ? "" : `${area.toFixed(2)}㎡`;
}

function toPercent(value: number): string {
  return `${Math.max(0, Math.min(100, value)).toFixed(3)}%`;
}

function toRpx(value: number): string {
  return `${value.toFixed(2)}rpx`;
}

function toMappedPoint(
  point: Point2D,
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): Point2D {
  const globalWidth = globalBounds.maxX - globalBounds.minX;
  const globalHeight = globalBounds.maxY - globalBounds.minY;
  return {
    x: ((point.x - globalBounds.minX) / globalWidth) * stageWidth,
    y: ((point.y - globalBounds.minY) / globalHeight) * stageHeight,
  };
}

function toStageBoxStyle(
  bounds: GeometryBounds,
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): string {
  const topLeft = toMappedPoint(
    { x: bounds.minX, y: bounds.minY },
    globalBounds,
    stageWidth,
    stageHeight,
  );
  const bottomRight = toMappedPoint(
    { x: bounds.maxX, y: bounds.maxY },
    globalBounds,
    stageWidth,
    stageHeight,
  );
  return [
    `left: ${toRpx(topLeft.x)}`,
    `top: ${toRpx(topLeft.y)}`,
    `width: ${toRpx(bottomRight.x - topLeft.x)}`,
    `height: ${toRpx(bottomRight.y - topLeft.y)}`,
  ].join("; ");
}

function toPolygonClipText(points: Point2D[], bounds: GeometryBounds): string {
  const width = bounds.maxX - bounds.minX;
  const height = bounds.maxY - bounds.minY;

  if (points.length < 3 || width <= 0 || height <= 0) {
    return "";
  }

  const polygon = points
    .map((point) => {
      const x = ((point.x - bounds.minX) / width) * 100;
      const y = ((point.y - bounds.minY) / height) * 100;
      return `${toPercent(x)} ${toPercent(y)}`;
    })
    .join(", ");
  return `clip-path: polygon(${polygon}); -webkit-clip-path: polygon(${polygon})`;
}

function toPolygonStyleText(
  points: Point2D[],
  globalBounds: GeometryBounds,
  stageWidth: number,
  stageHeight: number,
): string {
  const bounds = toBounds(points);

  if (!bounds) {
    return "";
  }

  return [
    toStageBoxStyle(bounds, globalBounds, stageWidth, stageHeight),
    toPolygonClipText(points, bounds),
  ].filter(Boolean).join("; ");
}

function toLineStyleText(
  p0: Point2D,
  p1: Point2D,
  globalBounds: GeometryBounds,
): string {
  const start = toMappedPoint(p0, globalBounds, PLAN_STAGE_WIDTH, PLAN_STAGE_HEIGHT);
  const end = toMappedPoint(p1, globalBounds, PLAN_STAGE_WIDTH, PLAN_STAGE_HEIGHT);
  const deltaX = end.x - start.x;
  const deltaY = end.y - start.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 0.5) {
    return "";
  }

  return [
    `left: ${toRpx(start.x)}`,
    `top: ${toRpx(start.y)}`,
    `width: ${toRpx(length)}`,
    `transform: rotate(${(Math.atan2(deltaY, deltaX) * 180 / Math.PI).toFixed(3)}deg)`,
  ].join("; ");
}

function toWallSegments(
  walls: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): PlanLine[] {
  const seenLocations = new Set<string>();
  const lines: PlanLine[] = [];

  for (const wall of walls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenLocations.has(locationKey)) {
      continue;
    }
    seenLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${lines.length + 1}`;
    const points = toWallPoints(wall);
    for (const [index, segment] of toSegments(points).entries()) {
      const styleText = toLineStyleText(segment.p0, segment.p1, globalBounds);
      if (styleText) {
        lines.push({
          id: `${wallId}-${index}`,
          kindClass: "wall-line-solid",
          styleText,
        });
      }
    }
  }

  return lines;
}

function toOpeningSegments(
  openings: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): PlanLine[] {
  const lines: PlanLine[] = [];

  for (const opening of openings) {
    const openingId = getString(opening.holeId) || getString(opening.id) ||
      `opening-${lines.length + 1}`;
    const kind = getString(opening.type) || getString(opening.tp) || "opening";
    const kindClass = `opening-type-${toClassSuffix(kind) || "opening"}`;
    for (const [index, segment] of toSegments(toOpeningPoints(opening)).entries()) {
      const styleText = toLineStyleText(segment.p0, segment.p1, globalBounds);
      if (styleText) {
        lines.push({
          id: `${openingId}-${index}`,
          kindClass,
          styleText,
        });
      }
    }
  }

  return lines;
}

function toStructureElements(
  elements: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): PlanElement[] {
  return elements
    .map((element, index): PlanElement | null => {
      const points = toStructureElementPoints(element);
      const styleText = toPolygonStyleText(
        points,
        globalBounds,
        PLAN_STAGE_WIDTH,
        PLAN_STAGE_HEIGHT,
      );

      if (!styleText) {
        return null;
      }

      const kind = getString(element.type) || getString(element.elementType) ||
        getString(element.tp) || "element";
      return {
        id: getString(element.elementId) || getString(element.id) || `element-${index + 1}`,
        kindClass: `structure-element-${toClassSuffix(kind) || "unknown"}`,
        styleText,
      };
    })
    .filter((element): element is PlanElement => element !== null);
}

function toConfirmRooms(
  sourceRooms: Record<string, unknown>[],
  globalBounds: GeometryBounds,
): ConfirmRoom[] {
  return sourceRooms
    .map((room, index): ConfirmRoom | null => {
      const points = toRoomPoints(room);
      const bounds = toBounds(points);

      if (!bounds) {
        return null;
      }

      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type) || "";
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        id,
        name: getString(room.name) || getString(room.roomName) || "未命名空间",
        planStyleText: toPolygonStyleText(
          points,
          globalBounds,
          PLAN_STAGE_WIDTH,
          PLAN_STAGE_HEIGHT,
        ),
        sortOrder: getNumber(room.displayOrder) ?? getNumber(room.display_order) ?? index,
        typeClass: `room-type-${toClassSuffix(roomType) || "unknown"}`,
      };
    })
    .filter((room): room is ConfirmRoom => room !== null)
    .sort((left, right) => left.sortOrder - right.sortOrder);
}

export function toConfirmStructure(structureSnapshot: StructureSnapshot): ConfirmStructure {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  const sourceWalls = getRecordList(structureSnapshot.walls);
  const sourceOpenings = getRecordList(structureSnapshot.openings);
  const sourceElements = getRecordList(structureSnapshot.element_mesh_summary);
  const globalBounds = buildGeometryBounds([
    ...sourceRooms.map(toRoomPoints),
    ...sourceWalls.map(toWallPoints),
    ...sourceOpenings.map(toOpeningPoints),
    ...sourceElements.map(toStructureElementPoints),
  ]);

  if (!globalBounds) {
    return {
      openingSegments: [],
      rooms: [],
      structureElements: [],
      wallSegments: [],
    };
  }

  const expandedBounds = expandBounds(globalBounds);
  return {
    openingSegments: toOpeningSegments(sourceOpenings, expandedBounds),
    rooms: toConfirmRooms(sourceRooms, expandedBounds),
    structureElements: toStructureElements(sourceElements, expandedBounds),
    wallSegments: toWallSegments(sourceWalls, expandedBounds),
  };
}
