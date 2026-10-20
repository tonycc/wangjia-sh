import type { components } from "../../../../packages/api-client/src/generated/schema";

type PlanDocument = components["schemas"]["PlanDocument"];

export interface PlanWallSegment {
  id: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  thickness: number;
}

export interface PlanFurnitureRect {
  id: string;
  x: number;
  y: number;
  rotation: number;
  width: number;
  depth: number;
  categoryId: string;
}

export interface PlanCanvasModel {
  viewBox: string;
  walls: PlanWallSegment[];
  furniture: PlanFurnitureRect[];
}

export function planCanvas(document: PlanDocument): PlanCanvasModel {
  const walls: PlanWallSegment[] = [];
  let minX = Number.POSITIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;
  const include = (x: number, y: number) => {
    minX = Math.min(minX, x);
    minY = Math.min(minY, y);
    maxX = Math.max(maxX, x);
    maxY = Math.max(maxY, y);
  };

  for (const [id, wall] of Object.entries(document.walls)) {
    const a = document.nodes[wall.a];
    const b = document.nodes[wall.b];
    if (!a || !b) continue;
    walls.push({ id, x1: a.x, y1: a.y, x2: b.x, y2: b.y, thickness: wall.thickness || 200 });
    const pad = (wall.thickness || 200) / 2;
    include(a.x - pad, a.y - pad);
    include(b.x + pad, b.y + pad);
  }
  const furniture = Object.entries(document.furniture).map(([id, item]) => {
    include(item.x - item.width / 2, item.y - item.depth / 2);
    include(item.x + item.width / 2, item.y + item.depth / 2);
    return {
      id,
      x: item.x,
      y: item.y,
      rotation: item.rotation,
      width: item.width,
      depth: item.depth,
      categoryId: item.categoryId,
    };
  });

  if (!Number.isFinite(minX)) {
    return { viewBox: "0 0 1000 1000", walls, furniture };
  }
  const pad = 400;
  minX -= pad;
  minY -= pad;
  maxX += pad;
  maxY += pad;
  const width = Math.max(1, maxX - minX);
  const height = Math.max(1, maxY - minY);
  return { viewBox: `${minX} ${-maxY} ${width} ${height}`, walls, furniture };
}
