import {
  WET_ROOM_TYPES,
  add,
  area,
  bounds,
  doorDirections,
  mul,
  normal,
  regions,
  sub,
  unit,
  wallPolygon,
  type Document,
  type MultiPolygon,
  type Region,
} from "@tonycc/plan-editor";

export interface StructureRoomFill {
  id: string;
  path: string;
  fill: string;
  wood: boolean;
  tile: boolean;
  labelX: number;
  labelY: number;
  name: string;
  areaText: string;
}

export interface StructurePillarFill {
  id: string;
  path: string;
  fill: string;
}

export interface StructureWallFill extends StructurePillarFill {
  structure: "load_bearing" | "partition" | "unknown" | "virtual";
  thickness: number;
  lengthMm: number;
  heightMm?: number;
  lowWall?: boolean;
  ax: number;
  ay: number;
  bx: number;
  by: number;
}

export interface StructureCanvasOptions {
  includeVirtualWalls?: boolean;
}

export interface StructureOpeningMark {
  id: string;
  kind: "window" | "swing" | "sliding" | "other";
  clearPath: string;
  lines: string[];
  arcPath?: string;
  leafPath?: string;
}

export interface StructureDimension {
  id: string;
  x: number;
  y: number;
  rotation: number;
  text: string;
  /** 尺寸线路径（含两端短刻度），世界坐标。 */
  linePath: string;
}

export interface StructureCanvasModel {
  viewBox: string;
  grid: { minX: number; minY: number; maxX: number; maxY: number; step: number };
  rooms: StructureRoomFill[];
  walls: StructureWallFill[];
  openings: StructureOpeningMark[];
  pillars: StructurePillarFill[];
  dimensions: StructureDimension[];
}

function multiPath(poly: MultiPolygon): string {
  return poly
    .flatMap((rings) =>
      rings.map((ring) => {
        if (!ring.length) return "";
        const head = ring[0];
        const body = ring.slice(1).map(([x, y]) => `L${x} ${y}`).join("");
        return `M${head[0]} ${head[1]}${body}Z`;
      }),
    )
    .filter(Boolean)
    .join("");
}

function includeBounds(
  include: (x: number, y: number) => void,
  poly: MultiPolygon,
) {
  for (const rings of poly) {
    for (const ring of rings) {
      for (const [x, y] of ring) include(x, y);
    }
  }
}

function labelPosition(region: Region): { x: number; y: number } {
  const b = bounds(region.polygon);
  const center = { x: (b.minX + b.maxX) / 2, y: (b.minY + b.maxY) / 2 };
  return region.room.anchor ?? center;
}

function isWoodFloor(region: Region): boolean {
  if (WET_ROOM_TYPES.has(region.room.type)) return false;
  if (region.room.floorMaterialId.includes("wood")) return true;
  return ["bedroom", "study"].includes(region.room.type);
}

function isTileFloor(region: Region): boolean {
  return WET_ROOM_TYPES.has(region.room.type) || region.room.floorMaterialId.includes("tile");
}

function roomFill(region: Region, wood: boolean, tile: boolean): string {
  if (wood) return "#f3e8d8";
  if (tile) return "#f7f8f8";
  if (["living", "living_dining", "dining", "hallway"].includes(region.room.type)) return "#f6f1e8";
  return "#fbfaf7";
}

function edgeDimensions(region: Region): StructureDimension[] {
  const out: StructureDimension[] = [];
  const outer = region.polygon[0]?.[0];
  if (!outer || outer.length < 2) return out;
  for (let i = 0; i < outer.length - 1; i += 1) {
    const [x0, y0] = outer[i];
    const [x1, y1] = outer[i + 1];
    const dx = x1 - x0;
    const dy = y1 - y0;
    const len = Math.hypot(dx, dy);
    if (len < 1600) continue;
    const u = unit({ x: dx, y: dy });
    const n = normal(u);
    // 标注落在房间内侧；外环多为逆时针，内法向为 -n
    const inset = mul(n, -160);
    const a = add({ x: x0, y: y0 }, inset);
    const b = add({ x: x1, y: y1 }, inset);
    // 两端略缩进，避免贴墙角
    const trim = Math.min(180, len * 0.08);
    const start = add(a, mul(u, trim));
    const end = add(b, mul(u, -trim));
    const tick = mul(n, 70);
    const mid = { x: (start.x + end.x) / 2, y: (start.y + end.y) / 2 };
    const labelAt = add(mid, mul(n, -90));
    let rotation = (Math.atan2(dy, dx) * 180) / Math.PI;
    if (rotation > 90 || rotation < -90) rotation += 180;
    const linePath = [
      `M${start.x} ${start.y}L${end.x} ${end.y}`,
      `M${start.x + tick.x} ${start.y + tick.y}L${start.x - tick.x} ${start.y - tick.y}`,
      `M${end.x + tick.x} ${end.y + tick.y}L${end.x - tick.x} ${end.y - tick.y}`,
    ].join("");
    out.push({
      id: `${region.id}-dim-${i}`,
      x: labelAt.x,
      y: labelAt.y,
      rotation,
      text: String(Math.round(len)),
      linePath,
    });
  }
  return out;
}

export function structureCanvas(
  document: Document,
  options?: StructureCanvasOptions,
): StructureCanvasModel {
  const rs = regions(document);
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

  const rooms: StructureRoomFill[] = [];
  const dimensions: StructureDimension[] = [];
  for (const region of rs) {
    if (region.room.type === "enclosed_recess" && region.parentRoomId) continue;
    if (region.room.type === "window_recess") continue;
    includeBounds(include, region.polygon);
    const wood = isWoodFloor(region);
    const tile = isTileFloor(region);
    const label = labelPosition(region);
    rooms.push({
      id: region.id,
      path: multiPath(region.polygon),
      fill: roomFill(region, wood, tile),
      wood,
      tile,
      labelX: label.x,
      labelY: label.y,
      name: region.room.name,
      areaText: `${(area(region.polygon) / 1e6).toFixed(2)}m²`,
    });
    dimensions.push(...edgeDimensions(region));
  }

  const walls: StructureWallFill[] = [];
  const includeVirtualWalls = options?.includeVirtualWalls ?? false;
  for (const [id, wall] of Object.entries(document.walls)) {
    const isVirtual = wall.structure === "virtual";
    if (isVirtual && !includeVirtualWalls) continue;
    const a = document.nodes[wall.a];
    const b = document.nodes[wall.b];
    if (!a || !b) continue;
    const lengthMm = Math.round(Math.hypot(b.x - a.x, b.y - a.y));
    if (isVirtual) {
      include(a.x, a.y);
      include(b.x, b.y);
      walls.push({
        id,
        path: `M${a.x} ${a.y}L${b.x} ${b.y}`,
        fill: "none",
        structure: "virtual",
        thickness: 0,
        lengthMm,
        ax: a.x,
        ay: a.y,
        bx: b.x,
        by: b.y,
      });
      continue;
    }
    const poly = wallPolygon(a, b, wall.thickness || 200);
    includeBounds(include, poly);
    const heightMm = Math.max(0, Math.round((wall.top ?? 2800) - (wall.bottom ?? 0)));
    // 飘窗台/反坎等低矮墙体（top ≤ 1200 mm）即使标为承重结构，也不应按通高承重墙画成实心黑墙。
    const lowWall = (wall.top ?? 2800) <= 1200 && heightMm <= 1200;
    const thick = !lowWall && ((wall.thickness || 200) >= 180 || wall.structure === "load_bearing");
    walls.push({
      id,
      path: multiPath(poly),
      fill: lowWall ? "#d9d6ce" : thick ? "#2f3330" : "#9ea39c",
      structure: wall.structure,
      thickness: wall.thickness,
      lengthMm,
      heightMm,
      lowWall,
      ax: a.x,
      ay: a.y,
      bx: b.x,
      by: b.y,
    });
  }

  const directions = doorDirections(document);
  const openings: StructureOpeningMark[] = [];
  for (const [id, opening] of Object.entries(document.openings)) {
    const wall = document.walls[opening.wallId];
    if (!wall) continue;
    const a = document.nodes[wall.a];
    const b = document.nodes[wall.b];
    if (!a || !b) continue;
    const u = unit(sub(b, a));
    const n = normal(u);
    const center = add(a, mul(u, opening.offset));
    const left = add(center, mul(u, -opening.width / 2));
    const right = add(center, mul(u, opening.width / 2));
    const clear = wallPolygon(left, right, (wall.thickness || 200) + 4, false);
    includeBounds(include, clear);
    const half = (wall.thickness || 200) / 2;
    const lines: string[] = [];
    const kind = opening.kind === "window"
      ? "window"
      : opening.kind === "sliding_door"
        ? "sliding"
        : opening.kind === "swing_door"
          ? "swing"
          : "other";

    if (kind === "window" || kind === "sliding") {
      for (const side of [-0.42, 0.42]) {
        const p0 = add(left, mul(n, side * half));
        const p1 = add(right, mul(n, side * half));
        lines.push(`M${p0.x} ${p0.y}L${p1.x} ${p1.y}`);
      }
      for (const p of [left, right]) {
        const p0 = add(p, mul(n, -half * 0.85));
        const p1 = add(p, mul(n, half * 0.85));
        lines.push(`M${p0.x} ${p0.y}L${p1.x} ${p1.y}`);
      }
    }

    let arcPath: string | undefined;
    let leafPath: string | undefined;
    const swing = directions.get(id)?.swing;
    if (swing) {
      leafPath = `M${swing.hinge.x} ${swing.hinge.y}L${swing.tip.x} ${swing.tip.y}`;
      const sweep = swing.anticlockwise ? 0 : 1;
      arcPath = `M${swing.closed.x} ${swing.closed.y}A${swing.radius} ${swing.radius} 0 0 ${sweep} ${swing.tip.x} ${swing.tip.y}`;
    }

    openings.push({
      id,
      kind,
      clearPath: multiPath(clear),
      lines,
      arcPath,
      leafPath,
    });
  }

  const pillars: StructurePillarFill[] = [];
  for (const [id, element] of Object.entries(document.structuralElements)) {
    if (element.kind !== "pillar") continue;
    const ring = element.polygon.map((p) => [p.x, p.y] as [number, number]);
    if (ring.length && (ring[0][0] !== ring[ring.length - 1][0] || ring[0][1] !== ring[ring.length - 1][1])) {
      ring.push(ring[0]);
    }
    const multi: MultiPolygon = [[ring]];
    includeBounds(include, multi);
    pillars.push({ id, path: multiPath(multi), fill: "#2f3330" });
  }

  if (!Number.isFinite(minX)) {
    return {
      viewBox: "0 0 1000 1000",
      grid: { minX: 0, minY: 0, maxX: 1000, maxY: 1000, step: 500 },
      rooms: [],
      walls: [],
      openings: [],
      pillars: [],
      dimensions: [],
    };
  }

  const pad = 700;
  minX -= pad;
  minY -= pad;
  maxX += pad;
  maxY += pad;
  const width = Math.max(1, maxX - minX);
  const height = Math.max(1, maxY - minY);
  return {
    viewBox: `${minX} ${-maxY} ${width} ${height}`,
    grid: { minX, minY, maxX, maxY, step: 500 },
    rooms,
    walls,
    openings,
    pillars,
    dimensions,
  };
}
