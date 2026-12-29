import {
  WET_ROOM_TYPES,
  contains,
  difference,
  furnitureStyle,
  isWallMounted,
  regions,
  structuralSurfaces,
  wallFinishes,
  type Document,
} from "@tonycc/plan-editor";
import type {
  PlanFurniture3DAssetCatalogItem,
  PlanFurnitureCatalogItem,
  PlanFurnitureCatalogResponse,
} from "./types";

export const MM_TO_M = 0.001;
export const ASSET_PRESET_PREFIX = "asset:";
export const WINDOW_CURTAIN_ID_PREFIX = "window-curtain:";
// 墙底低于地面时，门洞下方的墙体顶面与地面齐平，不应露出。
const FLOOR_LEVEL_TOLERANCE_MM = 10;
// 饰面向房间内移出，避免与墙体表面闪烁；小于踢脚线的突出量。
const WALL_FACE_OFFSET_MM = 3;
// 墙面相接、共线的误差。
const WALL_JOIN_M = 0.005;

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export interface VerticalPlane {
  point: { x: number; z: number };
  normal: { x: number; z: number };
}

/** 正在 3D 中放置的新家具，尺寸单位为毫米。 */
export interface PlacingItem {
  width: number;
  depth: number;
  height: number;
  isWallMounted: boolean;
}

/** 平面多边形（单位 m，采用 (x, y) 平面坐标，渲染时 rotateX(-PI/2) 映射到 (x, 0, -y)）。 */
export interface PlanePolygon {
  outer: [number, number][];
  holes: [number, number][][];
}

export interface RoomFloor3D {
  id: string;
  name: string;
  material: "wood" | "wet_tile" | "kitchen_tile" | "default";
  color: number;
  polygons: PlanePolygon[];
}

/** 一块墙体（整段或门窗上下的部分）、柱子或飘窗台体。 */
export interface StructureSolid3D {
  id: string;
  structure: "load_bearing" | "partition" | "unknown" | "bay_sill";
  polygons: PlanePolygon[];
  /** 底部与顶部标高 (m) */
  bottom: number;
  top: number;
}

/** 房间内一块竖直的矩形墙面，已扣除门窗并向房间内移出。 */
export interface WallFace3D {
  roomId: string;
  /** 所在墙体；柱子为 null。 */
  wallId: string | null;
  /** 单面墙标识 "{wallId}:{side}"；柱子为 null。 */
  faceKey: string | null;
  /** 生效的墙面材质（单面优先于整间房）；null 表示默认墙面。 */
  materialId: string | null;
  /** 从房间内看依次为左下、右下、右上、左上。 */
  corners: [Vec3, Vec3, Vec3, Vec3];
  /** 各角的纹理坐标 (m)：水平按世界位置，竖直从房间地面起，拆开的墙面因此仍能对齐。 */
  uvs: [number, number][];
  normal: Vec3;
  /** 所在房间的地面与顶面标高 (m) */
  floor: number;
  ceiling: number;
}

/** 同一房间内共线且相接的墙面；门窗上下拆开的部分也算在内。start / end 为沿墙方向的位置 (m)。 */
export interface WallRun3D extends VerticalPlane {
  start: number;
  end: number;
  floor: number;
  ceiling: number;
  faces: WallFace3D[];
}

export interface OpeningVisual3D {
  id: string;
  wallId: string;
  kind: "window" | "swing_door" | "sliding_door" | "opening";
  center: Vec3;
  rotationY: number;
  width: number;
  height: number;
  thickness: number;
  hinge?: "start" | "end" | null;
  swingSide?: "left" | "right" | null;
  /** 窗户窗帘挂装的局部 Z 方向：1 表示 +Z 侧为室内，-1 表示 -Z 侧为室内，0 表示不挂窗帘 */
  curtainSide?: 1 | -1 | 0;
  /** 窗帘样式：drape 为双层褶皱布帘+纱帘（客厅/卧室），sheer 为极简柔光纱帘（厨卫/窄窗） */
  curtainStyle?: "drape" | "sheer";
}

export interface FurnitureNode3D {
  id: string;
  categoryId: string;
  presetId: string;
  label: string;
  position: Vec3;
  rotationY: number;
  width: number;
  depth: number;
  height: number;
  color: number;
  modelGlbUrl?: string;
  /** 模型的缓存键；下载地址会失效并更换，键不变。 */
  modelKey?: string;
  resolvedAsset3DId?: string;
  isOutside: boolean;
  /** 挂在墙上的装饰：position.y 为底边标高，不画地面接触阴影。 */
  isWallMounted?: boolean;
  /** 由窗户自动派生的默认窗帘节点（尚未持久化到 document.furniture，点击换款后自动落位） */
  isVirtualWindowCurtain?: boolean;
  /** 仅用于无 GLB 兜底时的程序化窗帘样式 */
  curtainStyle?: "drape" | "sheer";
  /** 对应的 2D 户型毫米坐标与朝向（供一键换款落位使用） */
  planXMm?: number;
  planYMm?: number;
  planRotationDeg?: number;
}

export interface Scene3DBounds {
  minX: number;
  maxX: number;
  minZ: number;
  maxZ: number;
  maxY: number;
  center: Vec3;
  radius: number;
}

/**
 * 从 direction 方向看向 target 时，让户型外框全部进入画面所需的镜头距离。
 * direction 为单位向量，由 target 指向镜头；fov 为上下视角（度）。
 */
export function fitDistance(
  bounds: Pick<Scene3DBounds, "minX" | "maxX" | "minZ" | "maxZ" | "maxY">,
  target: Vec3,
  direction: Vec3,
  fov: number,
  aspect: number,
): number {
  // 四周留一点空，外墙厚度也算在内。
  const tanY = Math.tan((fov * Math.PI) / 360) * 0.92;
  const tanX = tanY * aspect;
  const flat = Math.hypot(direction.x, direction.z);
  const right = { x: direction.z / flat, z: -direction.x / flat };
  const up = { x: -direction.y * (direction.x / flat), y: flat, z: -direction.y * (direction.z / flat) };
  let distance = 0;
  for (const x of [bounds.minX, bounds.maxX]) {
    for (const y of [0, bounds.maxY]) {
      for (const z of [bounds.minZ, bounds.maxZ]) {
        const p = { x: x - target.x, y: y - target.y, z: z - target.z };
        const across = Math.abs(p.x * right.x + p.z * right.z) / tanX;
        const along = Math.abs(p.x * up.x + p.y * up.y + p.z * up.z) / tanY;
        const toward = p.x * direction.x + p.y * direction.y + p.z * direction.z;
        distance = Math.max(distance, toward + across, toward + along);
      }
    }
  }
  return distance;
}

export interface PlanScene3DData {
  rooms: RoomFloor3D[];
  solids: StructureSolid3D[];
  wallFaces: WallFace3D[];
  openings: OpeningVisual3D[];
  furniture: FurnitureNode3D[];
  bounds: Scene3DBounds;
}

export interface BuildPlanScene3DOptions {
  customByPresetId?: ReadonlyMap<string, PlanFurnitureCatalogItem>;
  builtinByCategory?: ReadonlyMap<string, PlanFurnitureCatalogItem>;
  assets3d?: readonly PlanFurniture3DAssetCatalogItem[];
  outsideFurnitureIds?: ReadonlySet<string>;
}

const CATEGORY_COLORS: Record<string, number> = {
  sofa: 0x8ea39b,
  "coffee-table": 0xc8a984,
  "tv-cabinet": 0x9b7e63,
  "lounge-chair": 0xa5b4a7,
  "side-table": 0xc9b08f,
  rug: 0xd9cfc0,
  curtain: 0xcfc3b2,
  "soft-decor": 0x9cb39e,
  bed: 0xb9c5d3,
  wardrobe: 0xd5cbbd,
  nightstand: 0xb89c7c,
  dresser: 0xc8b299,
  "kids-bed": 0xc5d3c6,
  "dining-set": 0xb8946e,
  "dining-table": 0xb8946e,
  chair: 0xa6896b,
  sideboard: 0xb79b7e,
  desk: 0xa78d70,
  bookshelf: 0x9f8367,
  sink: 0xd8dfe3,
  stove: 0x72787d,
  "kitchen-cabinet": 0xd8d3cb,
  refrigerator: 0xc9d2d8,
  toilet: 0xebeef0,
  washbasin: 0xe3e8eb,
  shower: 0xcbe0eb,
  vanity: 0xd7dce0,
  "washing-machine": 0xdbe0e4,
  "shoe-cabinet": 0xc4ab8d,
  "storage-cabinet": 0xc9b79f,
  "coat-rack": 0x9a8c7b,
  "wall-art": 0x8f7355,
  "wall-mirror": 0xb9a27f,
  "wall-tv": 0x1f2326,
  "wall-shelf": 0xb08a62,
  "wall-lamp": 0xf3e3c3,
};

/**
 * 将 2D 户型世界坐标（单位 mm，Y 轴向上）映射到 Three.js 右手坐标系（单位 m，Y 轴向上，-Z 对应 2D +Y）。
 */
export function planPointTo3D(xMm: number, yMm: number, elevMm = 0): Vec3 {
  return {
    x: xMm * MM_TO_M,
    y: elevMm * MM_TO_M,
    z: -yMm * MM_TO_M,
  };
}

/** planPointTo3D 的逆变换，取整到毫米。 */
export function scenePointToPlan(x: number, z: number): { x: number; y: number } {
  return { x: Math.round(x / MM_TO_M), y: Math.round(-z / MM_TO_M) };
}

/** 射线与高度为 y 的水平面的交点；射线不朝向该平面时返回 null。 */
export function rayAtHeight(origin: Vec3, direction: Vec3, y: number): { x: number; z: number } | null {
  if (Math.abs(direction.y) < 1e-6) return null;
  const distance = (y - origin.y) / direction.y;
  if (distance <= 0) return null;
  return { x: origin.x + direction.x * distance, z: origin.z + direction.z * distance };
}

/** 射线与竖直平面的交点；射线不朝向该平面时返回 null。 */
export function rayOnVerticalPlane(origin: Vec3, direction: Vec3, plane: VerticalPlane): Vec3 | null {
  const { point, normal } = plane;
  const facing = direction.x * normal.x + direction.z * normal.z;
  if (Math.abs(facing) < 1e-6) return null;
  const distance = ((point.x - origin.x) * normal.x + (point.z - origin.z) * normal.z) / facing;
  if (distance <= 0) return null;
  return {
    x: origin.x + direction.x * distance,
    y: origin.y + direction.y * distance,
    z: origin.z + direction.z * distance,
  };
}

/** 朝向为 normal 的家具，其局部 +X 的世界方向。 */
export function alongWall(normal: { x: number; z: number }): { x: number; z: number } {
  return { x: -normal.z, z: normal.x };
}

/** 家具正面（局部 -Z）的世界方向。 */
export function frontOf(rotationY: number): { x: number; z: number } {
  return { x: -Math.sin(rotationY), z: -Math.cos(rotationY) };
}

function positionAlong(normal: { x: number; z: number }, point: { x: number; z: number }): number {
  const axis = alongWall(normal);
  return point.x * axis.x + point.z * axis.z;
}

function faceSpan({ corners: [left, right], normal }: WallFace3D): [number, number] {
  const a = positionAlong(normal, left);
  const b = positionAlong(normal, right);
  return a < b ? [a, b] : [b, a];
}

/** 从 face 起，向两侧并入同一房间内共线且相接的墙面。 */
export function wallRun(faces: readonly WallFace3D[], face: WallFace3D): WallRun3D {
  const { corners: [point], normal, floor, ceiling } = face;
  let rest = faces.filter((other) =>
    other.roomId === face.roomId
    && other.normal.x * normal.x + other.normal.z * normal.z > 0.9999
    && Math.abs((other.corners[0].x - point.x) * normal.x + (other.corners[0].z - point.z) * normal.z) < WALL_JOIN_M);
  const joined: WallFace3D[] = [];
  let [start, end] = faceSpan(face);
  for (;;) {
    const touching = rest.filter((other) => {
      const [from, to] = faceSpan(other);
      return from <= end + WALL_JOIN_M && to >= start - WALL_JOIN_M;
    });
    if (touching.length === 0) break;
    joined.push(...touching);
    rest = rest.filter((other) => !touching.includes(other));
    start = Math.min(start, ...touching.map((other) => faceSpan(other)[0]));
    end = Math.max(end, ...touching.map((other) => faceSpan(other)[1]));
  }
  return { point, normal, start, end, floor, ceiling, faces: joined };
}

/** 墙饰当前所贴的墙面。 */
export function wallRunBehind(faces: readonly WallFace3D[], item: FurnitureNode3D): WallRun3D | null {
  const front = frontOf(item.rotationY);
  const face = faces.find((candidate) => {
    const { corners: [point], normal } = candidate;
    const gap = (item.position.x - point.x) * normal.x + (item.position.z - point.z) * normal.z;
    const [start, end] = faceSpan(candidate);
    const along = positionAlong(normal, item.position);
    return normal.x * front.x + normal.z * front.z > 0.9999
      && Math.abs(gap - item.depth / 2) < 0.01
      && along >= start && along <= end;
  });
  return face ? wallRun(faces, face) : null;
}

/** 把墙饰限制在墙面两端、地面、墙顶和房间顶面之内；center 为其中心，bottom 为底边标高 (m)。 */
export function fitOnWall(
  run: WallRun3D,
  center: { x: number; z: number },
  bottom: number,
  size: { width: number; height: number },
): Vec3 {
  const axis = alongWall(run.normal);
  const min = run.start + size.width / 2;
  const max = run.end - size.width / 2;
  const current = positionAlong(run.normal, center);
  const along = min > max ? (run.start + run.end) / 2 : Math.min(max, Math.max(min, current));
  const top = Math.min(run.ceiling, wallTopBetween(run, along - size.width / 2, along + size.width / 2));
  return {
    x: center.x + axis.x * (along - current),
    y: Math.max(run.floor, Math.min(bottom, top - size.height)),
    z: center.z + axis.z * (along - current),
  };
}

/** 墙面 from 到 to 之间最矮处的墙顶；整面落空的门洞不计。 */
function wallTopBetween(run: WallRun3D, from: number, to: number): number {
  const spans = run.faces.map((face) => ({ span: faceSpan(face), top: face.corners[2].y }));
  const cuts = [from, to, ...spans.flatMap(({ span }) => span).filter((x) => x > from && x < to)].sort((a, b) => a - b);
  let lowest = Number.POSITIVE_INFINITY;
  for (let i = 1; i < cuts.length; i += 1) {
    if (cuts[i] - cuts[i - 1] < WALL_JOIN_M) continue;
    const middle = (cuts[i] + cuts[i - 1]) / 2;
    const tops = spans.filter(({ span }) => span[0] <= middle && span[1] >= middle).map(({ top }) => top);
    if (tops.length > 0) lowest = Math.min(lowest, Math.max(...tops));
  }
  return lowest;
}

/** 能否在 3D 中拖动：窗户自动生成的窗帘还不是家具。 */
export function isDraggable(item: FurnitureNode3D): boolean {
  return !item.isVirtualWindowCurtain;
}

/**
 * 将 2D 逆时针角度（度，Y 轴向上）映射到 Three.js 绕 Y 轴旋转弧度。
 */
export function planRotationTo3D(rotationDeg: number): number {
  return (rotationDeg * Math.PI) / 180;
}

/**
 * 后端规范化派生的 GLB 资产默认正面朝向为 "+Z"（见 design_assets/derivation.py），
 * 而 2D 布局映射到 Three.js 后局部正面为 "-Z"，需要绕 Y 轴补偿旋转对齐。
 */
export function glbForwardAlignmentY(forwardAxis: "+Z" | "-Z" | "+X" | "-X" = "+Z"): number {
  switch (forwardAxis) {
    case "+Z":
      return Math.PI;
    case "-Z":
      return 0;
    case "+X":
      return Math.PI / 2;
    case "-X":
      return -Math.PI / 2;
  }
}

export function resolveRoomMaterial(
  roomType: string,
  floorMaterialId: string,
): { material: RoomFloor3D["material"]; color: number } {
  // 严格对齐参考图各空间地板样式与配色：
  // 1. 卫生间/浴室：600x600 暖水泥灰石纹砖 (#beb9b0)
  if (["bathroom", "toilet", "restroom", "shower"].includes(roomType)) {
    return { material: "wet_tile", color: 0xbeb9b0 };
  }
  // 2. 厨房/阳台：600x600 素雅浅米砖 (#dad0be)
  if (["kitchen", "balcony", "utility"].includes(roomType) || WET_ROOM_TYPES.has(roomType)) {
    return { material: "kitchen_tile", color: 0xdad0be };
  }
  // 3. 客餐厅与走廊玄关：800x800 奶油暖米大砖 (#e2d7c5)
  if (["living", "living_dining", "dining", "hallway", "entry"].includes(roomType)) {
    return { material: "default", color: 0xe2d7c5 };
  }
  // 4. 卧室与书房：温润浅橡木长条地板 (#ccb08c)
  if (["bedroom", "study"].includes(roomType) || floorMaterialId.includes("wood")) {
    return { material: "wood", color: 0xccb08c };
  }
  if (floorMaterialId.includes("tile")) {
    return { material: "kitchen_tile", color: 0xdad0be };
  }
  return { material: "default", color: 0xe2d7c5 };
}

function toPlanePolygons(polygon: [number, number][][][]): PlanePolygon[] {
  const toMeters = (ring: [number, number][]) =>
    ring.map(([x, y]) => [x * MM_TO_M, y * MM_TO_M] as [number, number]);
  return polygon
    .filter((rings) => rings.length > 0 && rings[0].length >= 3)
    .map((rings) => ({ outer: toMeters(rings[0]), holes: rings.slice(1).map(toMeters) }));
}

type StructureSurface = ReturnType<typeof structuralSurfaces>[number];

/**
 * 把按门窗高度切开的墙体重新合并：没有洞口的部分为整块，洞口上下各为一块。
 * 保留分层会在墙面中间留下接缝，露出里面的深色顶面。
 */
function mergeWallLayers(layers: StructureSurface[]): Pick<StructureSurface, "polygon" | "bottom" | "top">[] {
  const [first, ...rest] = [...layers].sort((a, b) => a.bottom - b.bottom);
  const cut = rest.flatMap((layer) => difference(first.polygon, layer.polygon));
  const full = cut.length > 0 ? difference(first.polygon, cut) : first.polygon;
  const pieces = new Map<string, Pick<StructureSurface, "polygon" | "bottom" | "top">[]>();
  for (const { polygon, bottom, top } of [first, ...rest]) {
    const around = difference(polygon, full).map((rings) => [rings]);
    for (const part of [full, ...around]) {
      const key = JSON.stringify(part);
      const stack = pieces.get(key) ?? [];
      const below = stack[stack.length - 1];
      if (below && Math.abs(below.top - bottom) < 1e-6) below.top = top;
      else stack.push({ polygon: part, bottom, top });
      pieces.set(key, stack);
    }
  }
  return [...pieces.values()].flat();
}

/** 识别低矮窗台墙与外侧平行窗墙之间夹出的飘窗区，生成实心飘窗台体并吸收原矮墙。 */
function buildBayWindowSills(document: Document): {
  sills: StructureSolid3D[];
  absorbedWallIds: Set<string>;
} {
  const sills: StructureSolid3D[] = [];
  const absorbedWallIds = new Set<string>();
  const windows: {
    wallId: string;
    thickness: number;
    hu: { x: number; y: number };
    left: { x: number; y: number };
    right: { x: number; y: number };
    center: { x: number; y: number };
    sillTop: number;
  }[] = [];

  for (const opening of Object.values(document.openings)) {
    if (opening.kind !== "window") continue;
    const hw = document.walls[opening.wallId];
    if (!hw || hw.structure === "virtual") continue;
    const ha = document.nodes[hw.a];
    const hb = document.nodes[hw.b];
    if (!ha || !hb) continue;
    const hlen = Math.hypot(hb.x - ha.x, hb.y - ha.y);
    if (hlen < 1) continue;
    const hu = { x: (hb.x - ha.x) / hlen, y: (hb.y - ha.y) / hlen };
    const center = { x: ha.x + hu.x * opening.offset, y: ha.y + hu.y * opening.offset };
    const half = opening.width / 2;
    windows.push({
      wallId: opening.wallId,
      thickness: hw.thickness || 200,
      hu,
      left: { x: center.x - hu.x * half, y: center.y - hu.y * half },
      right: { x: center.x + hu.x * half, y: center.y + hu.y * half },
      center,
      sillTop: (hw.bottom ?? 0) + (opening.sill ?? 0),
    });
  }
  if (!windows.length) return { sills, absorbedWallIds };

  for (const [wallId, w] of Object.entries(document.walls)) {
    if (w.structure === "virtual") continue;
    const wBottom = w.bottom ?? 0;
    const wTop = w.top ?? 2800;
    const wHeight = wTop - wBottom;
    if (wTop > 1200 || wHeight <= FLOOR_LEVEL_TOLERANCE_MM || wHeight > 1200) continue;
    const a = document.nodes[w.a];
    const b = document.nodes[w.b];
    if (!a || !b) continue;
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len < 200) continue;
    const u = { x: (b.x - a.x) / len, y: (b.y - a.y) / len };
    const n = { x: -u.y, y: u.x };
    const wThickness = w.thickness || 120;

    let best: { win: (typeof windows)[number]; dPerp: number; absPerp: number } | null = null;
    for (const win of windows) {
      if (win.wallId === wallId) continue;
      if (Math.abs(u.x * win.hu.x + u.y * win.hu.y) < 0.98) continue;
      const dPerp = (win.center.x - a.x) * n.x + (win.center.y - a.y) * n.y;
      const absPerp = Math.abs(dPerp);
      if (absPerp < (wThickness + win.thickness) / 2 + 120 || absPerp > 1200) continue;
      const t0 = (win.left.x - a.x) * u.x + (win.left.y - a.y) * u.y;
      const t1 = (win.right.x - a.x) * u.x + (win.right.y - a.y) * u.y;
      const overlap = Math.min(len, Math.max(t0, t1)) - Math.max(0, Math.min(t0, t1));
      if (overlap < Math.min(300, len * 0.5)) continue;
      if (!best || absPerp < best.absPerp) best = { win, dPerp, absPerp };
    }
    if (!best) continue;

    const dir = Math.sign(best.dPerp);
    const dInner = -dir * (wThickness / 2);
    const dOuter = best.dPerp - dir * (best.win.thickness / 2);
    const nLo = Math.min(dInner, dOuter);
    const nHi = Math.max(dInner, dOuter);
    if (nHi - nLo < 150) continue;

    const pt = (along: number, across: number): [number, number] => [
      (a.x + u.x * along + n.x * across) * MM_TO_M,
      (a.y + u.y * along + n.y * across) * MM_TO_M,
    ];
    const bottom = Math.max(0, wBottom);
    const top = Math.min(1200, Math.max(wTop, best.win.sillTop));
    if (top <= bottom + FLOOR_LEVEL_TOLERANCE_MM) continue;

    absorbedWallIds.add(wallId);
    sills.push({
      id: `bay-sill:${wallId}`,
      structure: "bay_sill",
      polygons: [{ outer: [pt(0, nLo), pt(len, nLo), pt(len, nHi), pt(0, nHi)], holes: [] }],
      bottom: bottom * MM_TO_M,
      top: top * MM_TO_M,
    });
  }

  return { sills, absorbedWallIds };
}

/** 墙体与柱子，形状取自共享包：转角、丁字口已补齐，门窗洞口已扣除。 */
function buildStructureSolids(
  document: Document,
  planRegions: ReturnType<typeof regions>,
): StructureSolid3D[] {
  const { sills, absorbedWallIds } = buildBayWindowSills(document);
  const wallLayers = new Map<string, StructureSurface[]>();
  const solids: StructureSolid3D[] = [...sills];
  const add = (
    id: string,
    structure: StructureSolid3D["structure"],
    { polygon, bottom, top }: Pick<StructureSurface, "polygon" | "bottom" | "top">,
  ) => {
    const polygons = toPlanePolygons(polygon);
    if (polygons.length === 0 || top <= bottom || top <= FLOOR_LEVEL_TOLERANCE_MM) return;
    solids.push({ id, structure, polygons, bottom: bottom * MM_TO_M, top: top * MM_TO_M });
  };
  for (const surface of structuralSurfaces(document, planRegions)) {
    const element = document.structuralElements[surface.id];
    if (element) {
      if (element.kind === "pillar") add(surface.id, "load_bearing", surface);
      continue;
    }
    // 墙体分层的标识为「墙体标识-层序号」。
    const wallId = surface.id.replace(/-\d+$/, "");
    if (document.walls[wallId] && !absorbedWallIds.has(wallId)) {
      wallLayers.set(wallId, [...(wallLayers.get(wallId) ?? []), surface]);
    }
  }
  for (const [wallId, layers] of wallLayers) {
    const { structure } = document.walls[wallId];
    if (structure === "virtual") continue;
    mergeWallLayers(layers).forEach((piece, index) => add(`${wallId}:${index}`, structure, piece));
  }
  return solids;
}

function buildWallFaces(document: Document, planRegions: ReturnType<typeof regions>): WallFace3D[] {
  return wallFinishes(document, planRegions).map(({ roomId, wallId, faceKey, materialId, start, end, inward, bottom, top }) => {
    const { floorElevation: floor = 0, ceilingHeight = Number.POSITIVE_INFINITY } = document.rooms[roomId] ?? {};
    const corner = (point: { x: number; y: number }, z: number) =>
      planPointTo3D(point.x + inward.x * WALL_FACE_OFFSET_MM, point.y + inward.y * WALL_FACE_OFFSET_MM, z);
    const uv = (point: { x: number; y: number }, z: number): [number, number] =>
      [(point.x * inward.y - point.y * inward.x) * MM_TO_M, (z - floor) * MM_TO_M];
    return {
      roomId,
      wallId,
      faceKey,
      materialId,
      // 沿 start 到 end 方向房间在左侧，从房间内看 end 在左边。
      corners: [corner(end, bottom), corner(start, bottom), corner(start, top), corner(end, top)],
      uvs: [uv(end, bottom), uv(start, bottom), uv(start, top), uv(end, top)],
      normal: { x: inward.x, y: 0, z: -inward.y },
      floor: floor * MM_TO_M,
      ceiling: (floor + ceilingHeight) * MM_TO_M,
    };
  });
}

/** 射线从房间内一侧最先碰到的墙面；忽略 minDistance 以内的墙面；direction 为单位向量时距离单位为 m。 */
export function pickWallFace(
  faces: readonly WallFace3D[],
  origin: Vec3,
  direction: Vec3,
  minDistance = 0,
): { face: WallFace3D; distance: number } | null {
  let nearest: { face: WallFace3D; distance: number } | null = null;
  for (const face of faces) {
    const { corners: [left, right, rightTop], normal } = face;
    const facing = direction.x * normal.x + direction.z * normal.z;
    if (facing > -1e-9) continue;
    const distance = ((left.x - origin.x) * normal.x + (left.z - origin.z) * normal.z) / facing;
    if (distance <= minDistance || (nearest && distance >= nearest.distance)) continue;
    const y = origin.y + direction.y * distance;
    if (y < left.y || y > rightTop.y) continue;
    const dx = right.x - left.x;
    const dz = right.z - left.z;
    const along = (origin.x + direction.x * distance - left.x) * dx + (origin.z + direction.z * distance - left.z) * dz;
    if (along < 0 || along > dx * dx + dz * dz) continue;
    nearest = { face, distance };
  }
  return nearest;
}

/** 点选结果：被墙体等挡住的家具和墙面都选不中；隔着玻璃能选中家具，不能选中墙面。 */
export function resolvePickTarget(
  furnitureDistance: number | null,
  wallDistance: number | null,
  structureHits: readonly { distance: number; seeThrough: boolean }[],
): "furniture" | "wall" | null {
  // 与饰面重合的命中来自饰面网格本身。
  const isBefore = (hit: { distance: number }, distance: number) => hit.distance < distance - 1e-4;
  const furniture = furnitureDistance !== null
    && !structureHits.some((hit) => !hit.seeThrough && isBefore(hit, furnitureDistance));
  const wall = wallDistance !== null && !structureHits.some((hit) => isBefore(hit, wallDistance));
  if (wall && !(furniture && furnitureDistance <= wallDistance)) return "wall";
  return furniture ? "furniture" : null;
}

/** 门窗组件的位置与尺寸；洞口高度以墙底为基准。 */
function buildOpeningVisuals(document: Document): OpeningVisual3D[] {
  return Object.entries(document.openings).flatMap(([id, opening]) => {
    const wall = document.walls[opening.wallId];
    const a = wall && document.nodes[wall.a];
    const b = wall && document.nodes[wall.b];
    if (!wall || wall.structure === "virtual" || !a || !b) return [];
    const length = Math.hypot(b.x - a.x, b.y - a.y);
    const bottom = Math.max(wall.bottom, wall.bottom + opening.sill);
    const top = Math.min(wall.top, wall.bottom + opening.head);
    if (length <= 0 || opening.width <= 0 || top <= bottom) return [];
    const ratio = opening.offset / length;
    return [{
      id,
      wallId: opening.wallId,
      kind: opening.kind,
      center: planPointTo3D(a.x + (b.x - a.x) * ratio, a.y + (b.y - a.y) * ratio, (bottom + top) / 2),
      rotationY: Math.atan2(b.y - a.y, b.x - a.x),
      width: opening.width * MM_TO_M,
      height: (top - bottom) * MM_TO_M,
      thickness: wall.thickness * MM_TO_M,
      hinge: opening.hinge ?? null,
      swingSide: opening.swingSide ?? null,
    }];
  });
}

/** 多边形每条边沿法线外扩 distance（孔洞相应缩小），用于略突出墙面的踢脚线。 */
export function expandPolygon(polygon: PlanePolygon, distance: number): PlanePolygon {
  const expand = (source: [number, number][], outward: 1 | -1): [number, number][] => {
    const ring = source.filter(([x, y], i) => {
      const [px, py] = source[(i + source.length - 1) % source.length];
      return Math.hypot(x - px, y - py) > 1e-6;
    });
    const area = ring.reduce((sum, [x, y], i) => {
      const [nx, ny] = ring[(i + 1) % ring.length];
      return sum + x * ny - nx * y;
    }, 0);
    const sign = Math.sign(area) * outward;
    const edgeNormal = (i: number): [number, number] => {
      const [x, y] = ring[(i + ring.length) % ring.length];
      const [nx, ny] = ring[(i + 1) % ring.length];
      const length = Math.hypot(nx - x, ny - y);
      return [(sign * (ny - y)) / length, (-sign * (nx - x)) / length];
    };
    return ring.map(([x, y], i) => {
      const [ax, ay] = edgeNormal(i - 1);
      const [bx, by] = edgeNormal(i);
      // 极尖的角限制外扩长度。
      const scale = distance / Math.max(0.25, 1 + ax * bx + ay * by);
      return [x + (ax + bx) * scale, y + (ay + by) * scale];
    });
  };
  return { outer: expand(polygon.outer, 1), holes: polygon.holes.map((hole) => expand(hole, -1)) };
}

function pointInRing2D(px: number, py: number, ring: [number, number][]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0];
    const yi = ring[i][1];
    const xj = ring[j][0];
    const yj = ring[j][1];
    const intersect = yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi + 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function findRoomAtWorldXZ(wx: number, wz: number, rooms: RoomFloor3D[]): RoomFloor3D | null {
  const px = wx;
  const py = -wz;
  for (const room of rooms) {
    for (const poly of room.polygons) {
      if (poly.outer.length < 3) continue;
      if (!pointInRing2D(px, py, poly.outer)) continue;
      const inHole = poly.holes.some((hole) => hole.length >= 3 && pointInRing2D(px, py, hole));
      if (!inHole) return room;
    }
  }
  return null;
}

function resolveWindowCurtain(
  op: OpeningVisual3D,
  rooms: RoomFloor3D[],
): { curtainSide: 1 | -1 | 0; curtainStyle: "drape" | "sheer" } {
  if (op.kind !== "window" || op.width < 0.55) {
    return { curtainSide: 0, curtainStyle: "sheer" };
  }
  const probeDist = op.thickness / 2 + 0.32;
  const sinY = Math.sin(op.rotationY);
  const cosY = Math.cos(op.rotationY);

  const posRoom = findRoomAtWorldXZ(op.center.x + sinY * probeDist, op.center.z + cosY * probeDist, rooms);
  const negRoom = findRoomAtWorldXZ(op.center.x - sinY * probeDist, op.center.z - cosY * probeDist, rooms);

  let chosenSide: 1 | -1 | 0 = 0;
  let chosenRoom: RoomFloor3D | null = null;
  if (posRoom && !negRoom) {
    chosenSide = 1;
    chosenRoom = posRoom;
  } else if (negRoom && !posRoom) {
    chosenSide = -1;
    chosenRoom = negRoom;
  } else if (posRoom && negRoom) {
    // 两侧均为室内（如客厅与阳台之间内窗）：优先挂在主空间（卧室/客厅）一侧
    const score = (r: RoomFloor3D) => (r.material === "wood" || r.material === "default" ? 2 : 1);
    if (score(negRoom) > score(posRoom)) {
      chosenSide = -1;
      chosenRoom = negRoom;
    } else {
      chosenSide = 1;
      chosenRoom = posRoom;
    }
  } else {
    return { curtainSide: 0, curtainStyle: "sheer" };
  }

  const isWetOrCompact =
    chosenRoom.material === "wet_tile" ||
    chosenRoom.material === "kitchen_tile" ||
    op.width < 0.95;

  return {
    curtainSide: chosenSide,
    curtainStyle: isWetOrCompact ? "sheer" : "drape",
  };
}

/** 2D 家具关联的模型没有出现在 3D 家具库时，仍以资产 ID 作键。 */
function itemModelKey(item: PlanFurnitureCatalogItem): string {
  return item.design_asset_id ?? item.id;
}

function modelKeyOf(
  asset: PlanFurniture3DAssetCatalogItem | undefined,
  item: PlanFurnitureCatalogItem | undefined,
): string | undefined {
  if (asset?.model_glb_url) return asset.id;
  return item?.model_glb_url ? itemModelKey(item) : undefined;
}

/** 目录中该模型当前的下载地址。 */
export function catalogModelUrl(catalog: PlanFurnitureCatalogResponse, key: string): string | undefined {
  return (
    catalog.assets_3d?.find((asset) => asset.id === key)?.model_glb_url
    || catalog.items?.find((item) => item.model_glb_url && itemModelKey(item) === key)?.model_glb_url
    || undefined
  );
}

export function buildPlanScene3DData(
  document: Document,
  options?: BuildPlanScene3DOptions,
): PlanScene3DData {
  let minX = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let minZ = Number.POSITIVE_INFINITY;
  let maxZ = Number.NEGATIVE_INFINITY;
  let maxY = 2.8;

  const includePoint = (x: number, z: number, y = 0) => {
    if (!Number.isFinite(x) || !Number.isFinite(z)) return;
    minX = Math.min(minX, x);
    maxX = Math.max(maxX, x);
    minZ = Math.min(minZ, z);
    maxZ = Math.max(maxZ, z);
    if (Number.isFinite(y)) {
      maxY = Math.max(maxY, y);
    }
  };

  // 1. 房间地面
  const planRegions = regions(document);
  const rooms: RoomFloor3D[] = planRegions.map((region) => {
    const { material, color } = resolveRoomMaterial(
      region.room.type,
      region.room.floorMaterialId,
    );
    const polygons = toPlanePolygons(region.polygon);
    for (const { outer } of polygons) for (const [x, y] of outer) includePoint(x, -y, 0);
    return {
      id: region.id,
      name: region.room.name,
      material,
      color,
      polygons,
    };
  });

  // 2. 墙体与柱子
  const solids = buildStructureSolids(document, planRegions);
  for (const { polygons, top } of solids) {
    for (const { outer } of polygons) for (const [x, y] of outer) includePoint(x, -y, top);
  }

  // 3. 门窗
  const openings = buildOpeningVisuals(document);

  // 为所有窗户自动解析室内侧方向与窗帘款式（确保窗帘始终挂在室内一侧，不穿墙到室外）
  for (const op of openings) {
    if (op.kind === "window") {
      const curtain = resolveWindowCurtain(op, rooms);
      op.curtainSide = curtain.curtainSide;
      op.curtainStyle = curtain.curtainStyle;
    }
  }

  // 4. 家具实体（与 2D 坐标、旋转、尺寸严格一一对应，默认优先使用 3D 家具库中的模型）
  const assets3d = options?.assets3d ?? [];
  const assets3dById = new Map<string, PlanFurniture3DAssetCatalogItem>(
    assets3d.map((asset) => [asset.id, asset]),
  );
  const assets3dByLayoutCategory = new Map<string, PlanFurniture3DAssetCatalogItem[]>();
  for (const asset of assets3d) {
    if (!asset.layout_category) continue;
    const list = assets3dByLayoutCategory.get(asset.layout_category) ?? [];
    list.push(asset);
    assets3dByLayoutCategory.set(asset.layout_category, list);
  }

  const pickDefault3DAsset = (
    categoryId: string,
    widthMm: number,
    depthMm: number,
    heightMm: number,
  ): PlanFurniture3DAssetCatalogItem | undefined => {
    const candidates = assets3dByLayoutCategory.get(categoryId);
    if (!candidates?.length) return undefined;
    const relErr = (asset: PlanFurniture3DAssetCatalogItem): number => {
      const rw = Math.abs(asset.width_mm - widthMm) / Math.max(widthMm, 1);
      const rd = Math.abs(asset.depth_mm - depthMm) / Math.max(depthMm, 1);
      const rh = Math.abs(asset.height_mm - heightMm) / Math.max(heightMm, 1);
      return rw + rd + rh;
    };
    return [...candidates].sort((a, b) => relErr(a) - relErr(b) || a.code.localeCompare(b.code))[0];
  };

  const furniture: FurnitureNode3D[] = Object.entries(document.furniture).map(([id, item]) => {
    const explicitAsset = item.presetId.startsWith(ASSET_PRESET_PREFIX)
      ? assets3dById.get(item.presetId.slice(ASSET_PRESET_PREFIX.length))
      : undefined;
    // 选了目录款式或开放式淋浴区就按对应语义显示，不被独立淋浴房等 3D 家具库模型替换。
    const style = furnitureStyle(item);
    const openShower = item.categoryId === "shower" && item.presetId === "shower-open-1";
    const matched2d =
      options?.customByPresetId?.get(item.presetId) ??
      (!style && !openShower && !item.presetId.startsWith("custom:") && !item.presetId.startsWith(ASSET_PRESET_PREFIX)
        ? options?.builtinByCategory?.get(item.categoryId)
        : undefined);
    const linkedAsset = matched2d?.design_asset_id
      ? assets3dById.get(matched2d.design_asset_id)
      : undefined;
    const defaultAsset =
      !style && !openShower && !explicitAsset && !linkedAsset && !matched2d?.model_glb_url
        ? pickDefault3DAsset(item.categoryId, item.width, item.depth, item.height || 750)
        : undefined;
    const resolvedAsset = explicitAsset ?? linkedAsset ?? defaultAsset;

    const wallMounted = isWallMounted(item);
    // 墙面按实际标高绘制，墙饰随之加上地面标高；地面和落地家具都画在 0 高度。
    const floor = wallMounted
      ? planRegions.find((region) => contains(region.polygon, item))?.room.floorElevation ?? 0
      : 0;
    const pos = planPointTo3D(item.x, item.y, floor + (item.elevation ?? 0));
    const width = Math.max(50, item.width) * MM_TO_M;
    // 墙饰按实际厚度显示，放大会嵌入墙体。
    const depth = (wallMounted ? item.depth : Math.max(50, item.depth)) * MM_TO_M;
    const height = Math.max(20, item.height || 750) * MM_TO_M;
    includePoint(pos.x, pos.z, pos.y + height);

    return {
      id,
      categoryId: item.categoryId,
      presetId: item.presetId,
      label: explicitAsset?.name || matched2d?.name || style?.label || resolvedAsset?.name || item.categoryId,
      position: pos,
      rotationY: planRotationTo3D(item.rotation),
      width,
      depth,
      height,
      color: CATEGORY_COLORS[item.categoryId] ?? 0xb8b1a6,
      modelGlbUrl: resolvedAsset?.model_glb_url || matched2d?.model_glb_url || undefined,
      modelKey: modelKeyOf(resolvedAsset, matched2d),
      resolvedAsset3DId: resolvedAsset?.id,
      isOutside: Boolean(options?.outsideFurnitureIds?.has(id)),
      isWallMounted: wallMounted,
    };
  });

  // 5. 为尚未手动放置窗帘的窗户生成可点选/可换款的默认 3D 窗帘节点（默认优先匹配 3D 家具库窗帘模型）
  for (const op of openings) {
    if (op.kind !== "window" || (op.curtainSide !== 1 && op.curtainSide !== -1)) continue;
    const isDrape = op.curtainStyle !== "sheer";
    const curtainDepthM = isDrape ? 0.14 : 0.06;
    const curtainWidthM = op.width + (isDrape ? 0.2 : 0.06);
    const curtainTopY = op.center.y + op.height / 2 + 0.08;
    const curtainBottomY = isDrape
      ? Math.max(0.02, Math.min(op.center.y - op.height / 2 - 0.12, 0.04))
      : Math.max(0.04, op.center.y - op.height / 2 - 0.06);
    const curtainHeightM = Math.max(0.45, curtainTopY - curtainBottomY);

    const wallOffsetM = op.thickness / 2 + curtainDepthM / 2 + 0.02;
    const cx = op.center.x + Math.sin(op.rotationY) * op.curtainSide * wallOffsetM;
    const cz = op.center.z + Math.cos(op.rotationY) * op.curtainSide * wallOffsetM;

    // 若该窗户附近已存在手动摆放或已换款的真实窗帘节点，则不再生成默认虚拟窗帘
    const hasExistingCurtain = furniture.some(
      (f) =>
        f.categoryId === "curtain" &&
        Math.hypot(f.position.x - cx, f.position.z - cz) <= op.width / 2 + 0.55,
    );
    if (hasExistingCurtain) continue;

    // 家具局部正面为 -Z，让窗帘正面始终朝向室内方向（curtainSide）
    const curtainRotY = op.curtainSide === -1 ? op.rotationY : op.rotationY + Math.PI;
    const widthMm = Math.round(curtainWidthM / MM_TO_M);
    const depthMm = Math.round(curtainDepthM / MM_TO_M);
    const heightMm = Math.round(curtainHeightM / MM_TO_M);

    const defaultCurtainAsset = pickDefault3DAsset("curtain", widthMm, depthMm, heightMm);
    const builtinCurtain = options?.builtinByCategory?.get("curtain");
    const resolvedGlbUrl =
      defaultCurtainAsset?.model_glb_url || builtinCurtain?.model_glb_url || undefined;
    const resolvedAsset3DId =
      defaultCurtainAsset?.id || builtinCurtain?.design_asset_id || undefined;
    const resolvedLabel = defaultCurtainAsset?.name || builtinCurtain?.name || "窗帘";

    furniture.push({
      id: `${WINDOW_CURTAIN_ID_PREFIX}${op.id}`,
      categoryId: "curtain",
      presetId: defaultCurtainAsset
        ? `${ASSET_PRESET_PREFIX}${defaultCurtainAsset.id}`
        : "curtain-default",
      label: resolvedLabel,
      position: { x: cx, y: curtainBottomY, z: cz },
      rotationY: curtainRotY,
      width: curtainWidthM,
      depth: curtainDepthM,
      height: curtainHeightM,
      color: CATEGORY_COLORS.curtain ?? 0xcfc3b2,
      modelGlbUrl: resolvedGlbUrl,
      modelKey: modelKeyOf(defaultCurtainAsset, builtinCurtain),
      resolvedAsset3DId,
      isOutside: false,
      isVirtualWindowCurtain: true,
      curtainStyle: op.curtainStyle,
      planXMm: Math.round(cx / MM_TO_M),
      planYMm: Math.round(-cz / MM_TO_M),
      planRotationDeg: ((Math.round((curtainRotY * 180) / Math.PI) % 360) + 360) % 360,
    });
  }

  if (!Number.isFinite(minX)) {
    minX = -4;
    maxX = 4;
    minZ = -4;
    maxZ = 4;
  }

  const centerX = (minX + maxX) / 2;
  const centerZ = (minZ + maxZ) / 2;
  const spanX = Math.max(2, maxX - minX);
  const spanZ = Math.max(2, maxZ - minZ);
  const radius = Math.hypot(spanX, spanZ) / 2;

  return {
    rooms,
    solids,
    wallFaces: buildWallFaces(document, planRegions),
    openings,
    furniture,
    bounds: {
      minX,
      maxX,
      minZ,
      maxZ,
      maxY,
      center: { x: centerX, y: 0, z: centerZ },
      radius,
    },
  };
}
