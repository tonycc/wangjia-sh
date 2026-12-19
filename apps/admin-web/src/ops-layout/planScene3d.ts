import { WET_ROOM_TYPES, isWallMounted, regions, type Document } from "@tonycc/plan-editor";
import type {
  PlanFurniture3DAssetCatalogItem,
  PlanFurnitureCatalogItem,
} from "../api/planFurniture";

export const MM_TO_M = 0.001;
export const ASSET_PRESET_PREFIX = "asset:";
export const WINDOW_CURTAIN_ID_PREFIX = "window-curtain:";
const DEFAULT_WALL_HEIGHT_MM = 2800;
const MIN_WALL_SEGMENT_MM = 1;

export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export interface RoomFloor3D {
  id: string;
  name: string;
  material: "wood" | "wet_tile" | "kitchen_tile" | "default";
  color: number;
  /** 外环及孔洞点集（单位 m，采用 (x, y) 平面坐标，渲染时 rotateX(-PI/2) 映射到 (x, 0, -y)）。 */
  polygons: { outer: [number, number][]; holes: [number, number][][] }[];
}

export interface WallBox3D {
  id: string;
  wallId: string;
  structure: "load_bearing" | "partition" | "unknown";
  center: Vec3;
  rotationY: number;
  /** 沿墙长度 (m) */
  length: number;
  /** 高度 (m) */
  height: number;
  /** 厚度 (m) */
  thickness: number;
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
  resolvedAsset3DId?: string;
  isOutside: boolean;
  /** 挂在墙上的装饰：position.y 为离地高度，不画地面接触阴影。 */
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

export interface PlanScene3DData {
  rooms: RoomFloor3D[];
  wallBoxes: WallBox3D[];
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

interface WallOpeningSlice {
  id: string;
  kind: OpeningVisual3D["kind"];
  startMm: number;
  endMm: number;
  sillMm: number;
  headMm: number;
  hinge?: "start" | "end" | null;
  swingSide?: "left" | "right" | null;
}

/**
 * 将单面墙按附着门窗洞口切分为多个无重叠实墙块（左右实墙、窗台下墙、过梁上墙）及门窗视觉项。
 */
export function sliceWallWithOpenings(params: {
  wallId: string;
  structure: WallBox3D["structure"];
  ax: number;
  ay: number;
  bx: number;
  by: number;
  thicknessMm: number;
  bottomMm: number;
  topMm: number;
  openings: WallOpeningSlice[];
}): { boxes: WallBox3D[]; openings: OpeningVisual3D[] } {
  const dx = params.bx - params.ax;
  const dy = params.by - params.ay;
  const lengthMm = Math.hypot(dx, dy);
  if (lengthMm < MIN_WALL_SEGMENT_MM) {
    return { boxes: [], openings: [] };
  }

  const bottomMm = Number.isFinite(params.bottomMm) ? params.bottomMm : 0;
  const topMm =
    Number.isFinite(params.topMm) && params.topMm > bottomMm
      ? params.topMm
      : bottomMm + DEFAULT_WALL_HEIGHT_MM;
  const thicknessM = Math.max(40, params.thicknessMm || 120) * MM_TO_M;
  const ux = dx / lengthMm;
  const uy = dy / lengthMm;
  const rotationY = Math.atan2(dy, dx);

  const normalizedOpenings = params.openings
    .map((op) => {
      const startMm = Math.max(0, Math.min(lengthMm, op.startMm));
      const endMm = Math.max(0, Math.min(lengthMm, op.endMm));
      const sillMm = Math.max(bottomMm, Math.min(topMm, op.sillMm));
      const headMm = Math.max(sillMm, Math.min(topMm, op.headMm));
      return { ...op, startMm, endMm, sillMm, headMm };
    })
    .filter((op) => op.endMm - op.startMm >= MIN_WALL_SEGMENT_MM && op.headMm - op.sillMm >= MIN_WALL_SEGMENT_MM)
    .sort((a, b) => a.startMm - b.startMm || a.endMm - b.endMm);

  const boxes: WallBox3D[] = [];
  const visuals: OpeningVisual3D[] = [];

  const pushBox = (suffix: string, segStartMm: number, segEndMm: number, y0Mm: number, y1Mm: number) => {
    const segLenMm = segEndMm - segStartMm;
    const segHeightMm = y1Mm - y0Mm;
    if (segLenMm < MIN_WALL_SEGMENT_MM || segHeightMm < MIN_WALL_SEGMENT_MM) return;
    const midDist = (segStartMm + segEndMm) / 2;
    const mx = params.ax + ux * midDist;
    const my = params.ay + uy * midDist;
    const myElev = (y0Mm + y1Mm) / 2;
    boxes.push({
      id: `${params.wallId}:${suffix}`,
      wallId: params.wallId,
      structure: params.structure,
      center: planPointTo3D(mx, my, myElev),
      rotationY,
      length: segLenMm * MM_TO_M,
      height: segHeightMm * MM_TO_M,
      thickness: thicknessM,
    });
  };

  let cursorMm = 0;
  normalizedOpenings.forEach((op, idx) => {
    const startMm = Math.max(cursorMm, op.startMm);
    if (startMm > cursorMm + MIN_WALL_SEGMENT_MM) {
      pushBox(`solid-${idx}`, cursorMm, startMm, bottomMm, topMm);
    }
    const endMm = Math.max(startMm, op.endMm);
    if (endMm > startMm + MIN_WALL_SEGMENT_MM) {
      // 窗台下实墙
      if (op.sillMm > bottomMm + MIN_WALL_SEGMENT_MM) {
        pushBox(`sill-${idx}`, startMm, endMm, bottomMm, op.sillMm);
      }
      // 洞口上方过梁墙
      if (topMm > op.headMm + MIN_WALL_SEGMENT_MM) {
        pushBox(`head-${idx}`, startMm, endMm, op.headMm, topMm);
      }
      const midDist = (startMm + endMm) / 2;
      const mx = params.ax + ux * midDist;
      const my = params.ay + uy * midDist;
      const myElev = (op.sillMm + op.headMm) / 2;
      visuals.push({
        id: op.id,
        wallId: params.wallId,
        kind: op.kind,
        center: planPointTo3D(mx, my, myElev),
        rotationY,
        width: (endMm - startMm) * MM_TO_M,
        height: (op.headMm - op.sillMm) * MM_TO_M,
        thickness: thicknessM,
        hinge: op.hinge ?? null,
        swingSide: op.swingSide ?? null,
      });
      cursorMm = endMm;
    }
  });

  if (lengthMm > cursorMm + MIN_WALL_SEGMENT_MM) {
    pushBox("solid-tail", cursorMm, lengthMm, bottomMm, topMm);
  }

  return { boxes, openings: visuals };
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
  const rooms: RoomFloor3D[] = regions(document).map((region) => {
    const { material, color } = resolveRoomMaterial(
      region.room.type,
      region.room.floorMaterialId,
    );
    const polygons = region.polygon
      .filter((rings) => rings.length > 0 && rings[0].length >= 3)
      .map((rings) => {
        const outer: [number, number][] = rings[0].map(([x, y]) => {
          const mx = x * MM_TO_M;
          const my = y * MM_TO_M;
          includePoint(mx, -my, 0);
          return [mx, my];
        });
        const holes: [number, number][][] = rings.slice(1).map((ring) =>
          ring.map(([x, y]) => [x * MM_TO_M, y * MM_TO_M] as [number, number]),
        );
        return { outer, holes };
      });
    return {
      id: region.id,
      name: region.room.name,
      material,
      color,
      polygons,
    };
  });

  // 2. 按墙体归类门窗洞口（opening.offset 为洞口中心点沿墙偏移，与 structureCanvas 保持一致）
  const openingsByWall = new Map<string, WallOpeningSlice[]>();
  for (const [id, opening] of Object.entries(document.openings)) {
    const list = openingsByWall.get(opening.wallId) ?? [];
    const halfWidth = opening.width / 2;
    list.push({
      id,
      kind: opening.kind,
      startMm: opening.offset - halfWidth,
      endMm: opening.offset + halfWidth,
      sillMm: opening.sill,
      headMm: opening.head,
      hinge: opening.hinge ?? null,
      swingSide: opening.swingSide ?? null,
    });
    openingsByWall.set(opening.wallId, list);
  }

  // 3. 实体墙体（过滤虚墙）
  const wallBoxes: WallBox3D[] = [];
  const openings: OpeningVisual3D[] = [];
  for (const [wallId, wall] of Object.entries(document.walls)) {
    if (wall.structure === "virtual") continue;
    const nodeA = document.nodes[wall.a];
    const nodeB = document.nodes[wall.b];
    if (!nodeA || !nodeB) continue;

    const pA = planPointTo3D(nodeA.x, nodeA.y, wall.top || DEFAULT_WALL_HEIGHT_MM);
    const pB = planPointTo3D(nodeB.x, nodeB.y, wall.top || DEFAULT_WALL_HEIGHT_MM);
    includePoint(pA.x, pA.z, pA.y);
    includePoint(pB.x, pB.z, pB.y);

    const sliced = sliceWallWithOpenings({
      wallId,
      structure: wall.structure,
      ax: nodeA.x,
      ay: nodeA.y,
      bx: nodeB.x,
      by: nodeB.y,
      thicknessMm: wall.thickness,
      bottomMm: wall.bottom,
      topMm: wall.top,
      openings: openingsByWall.get(wallId) ?? [],
    });
    wallBoxes.push(...sliced.boxes);
    openings.push(...sliced.openings);
  }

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
    const matched2d =
      options?.customByPresetId?.get(item.presetId) ??
      (!item.presetId.startsWith("custom:") && !item.presetId.startsWith(ASSET_PRESET_PREFIX)
        ? options?.builtinByCategory?.get(item.categoryId)
        : undefined);
    const linkedAsset = matched2d?.design_asset_id
      ? assets3dById.get(matched2d.design_asset_id)
      : undefined;
    const defaultAsset =
      !explicitAsset && !linkedAsset && !matched2d?.model_glb_url
        ? pickDefault3DAsset(item.categoryId, item.width, item.depth, item.height || 750)
        : undefined;
    const resolvedAsset = explicitAsset ?? linkedAsset ?? defaultAsset;

    const wallMounted = isWallMounted(item);
    const pos = planPointTo3D(item.x, item.y, item.elevation ?? 0);
    const width = Math.max(50, item.width) * MM_TO_M;
    // 墙饰按实际厚度显示，放大会嵌入墙体。
    const depth = (wallMounted ? item.depth : Math.max(50, item.depth)) * MM_TO_M;
    const height = Math.max(20, item.height || 750) * MM_TO_M;
    includePoint(pos.x, pos.z, pos.y + height);

    return {
      id,
      categoryId: item.categoryId,
      presetId: item.presetId,
      label: explicitAsset?.name || matched2d?.name || resolvedAsset?.name || item.categoryId,
      position: pos,
      rotationY: planRotationTo3D(item.rotation),
      width,
      depth,
      height,
      color: CATEGORY_COLORS[item.categoryId] ?? 0xb8b1a6,
      modelGlbUrl: resolvedAsset?.model_glb_url || matched2d?.model_glb_url || undefined,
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
    wallBoxes,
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
