import type { components } from "@tonycc/api-client";
import { composeWithSeedDisposition, withoutFurniture, type SeedDisposition } from "./compose";
import { box, contains } from "./internal/geometry";
import { importStructure } from "./internal/import";
import { catalog } from "./internal/layout";
import { isWallMounted } from "./internal/floor-items";
import { clone, type Furniture, type Point } from "./internal/model";
import { presets } from "./internal/presets";
import { regions } from "./internal/projection";
import { normalize } from "./internal/topology";
import {
  addWallToDocument,
  moveWallEndpointInDocument,
  moveWallInDocument,
  removeWallFromDocument,
  snapWallPoint as computeWallSnap,
  updateWallInDocument,
  wallAt as findWallAt,
  type WallAddOptions,
  type WallSnapResult,
  type WallUpdatePatch,
} from "./internal/wall-edit";

const RESERVED_FURNITURE_IDS = new Set(["__proto__", "constructor", "prototype"]);
const DUPLICATE_OFFSETS: readonly (readonly [number, number])[] = [
  [300, 300],
  [-300, 300],
  [300, -300],
  [-300, -300],
  [0, 300],
  [300, 0],
  [0, 0],
];

type PlanDocument = components["schemas"]["PlanDocument"];
type PlanLayoutSeed = components["schemas"]["PlanLayoutSeed"];
type StructureSnapshot = components["schemas"]["StructureSnapshot"];

export interface LayoutDraft {
  readonly document: PlanDocument;
  readonly importIssues: readonly string[];
  readonly version: number | null;
  readonly seedDisposition: SeedDisposition;
  readonly structureSnapshotId: string;
  readonly structureModified: boolean;
  furnitureAt(point: Point): string | null;
  roomAt(point: Point): string | null;
  wallAt(point: Point, tolerance?: number): string | null;
  snapWallPoint(point: Point, anchor?: Point): WallSnapResult;
  wallOpenings(wallId: string): string[];
  /** 绘制一段新墙并更新拓扑与房间锚点，返回新建墙 ID；长度不足或参数无效返回 null。 */
  addWall(a: Point, b: Point, options?: WallAddOptions): string | null;
  /** 修改墙体厚度、类型或标高，返回更新后的墙 ID（若发生共线合并可能变更）或 null。 */
  updateWall(id: string, patch: WallUpdatePatch): string | null;
  /** 沿法向平移整堵墙（单位 mm），返回移动后的墙 ID；若会压扁相邻空间或与门窗冲突返回 null。 */
  moveWall(id: string, offsetMm: number): string | null;
  /** 拖动墙体单个端点到新坐标，返回移动后的墙 ID；长度不足或越界返回 null。 */
  moveWallEndpoint(id: string, endpoint: "a" | "b", point: Point): string | null;
  /** 拆除指定墙体并级联清理附着门窗洞口。 */
  removeWall(id: string): boolean;
  canUndo(): boolean;
  undo(): boolean;
  categories(): { id: string; label: string }[];
  /** 在指定房间内坐标添加一件家具，返回新建家具 ID；落点不在房间内或品类无效时返回 null。 */
  add(
    categoryId: string,
    point: Point,
    options?: {
      width?: number;
      depth?: number;
      height?: number;
      rotation?: number;
      presetId?: string;
    },
  ): string | null;
  /** 复制一件已有家具到同房间（或有效房间）内安全偏移处，返回新建家具 ID。 */
  duplicate(id: string): string | null;
  /** 原地更换家具款式/品类与尺寸，保留位置 (x, y) 与朝向 rotation，支持撤销。 */
  replace(
    id: string,
    target: {
      categoryId: string;
      presetId?: string;
      width?: number;
      depth?: number;
      height?: number;
    },
  ): boolean;
  move(id: string, x: number, y: number): void;
  rotate(id: string, degrees: number): void;
  remove(id: string): void;
  /** 修改指定房间的名称与用途（如卧室改为书房），同步更新底稿与当前画布。 */
  renameRoom(id: string, name: string, type: string): void;
  /** 按家具目录尺码阶梯放大/缩小；无更多档位时保持不变。 */
  resize(id: string, step: 1 | -1): void;
  /** 设为指定宽深（毫米），用于目录尺码选择。 */
  setSize(id: string, width: number, depth: number, height?: number): void;
  /** 缩放至指定宽深（毫米）；proportional 等比夹紧，free 按双轴独立夹紧。 */
  scaleTo(id: string, width: number, depth: number, mode?: "proportional" | "free"): void;
  /** 缩放时宽、深各自的下限（毫米）：通常为 200，本就更薄的家具以其原有边长为准。 */
  minSize(id: string): { width: number; depth: number };
  sizeOptions(id: string): { width: number; depth: number; height: number }[];
  seed(): PlanLayoutSeed;
  commitPreview(): { seed: PlanLayoutSeed; preview: PlanDocument };
  acknowledge(version: number | null, preview: PlanDocument): void;
}

export function createLayoutDraft(input: {
  snapshot: StructureSnapshot;
  planId: string;
  name: string;
  saved: PlanLayoutSeed | null;
  version: number | null;
  structureSnapshotId: string;
  /** 确认页改过的空间名称/用途，在自动布局前写回。 */
  roomEdits?: Record<string, { name?: string; type?: string }>;
}): LayoutDraft {
  const imported = importStructure(input.snapshot, input.planId, input.name);
  let structureModified = false;
  if (input.saved?.structure) {
    imported.document.nodes = clone(input.saved.structure.nodes);
    imported.document.walls = clone(input.saved.structure.walls);
    imported.document.openings = clone(input.saved.structure.openings);
    imported.document.rooms = clone(input.saved.structure.rooms);
    const normalized = normalize(imported.document, [], true);
    imported.document = normalized;
    structureModified = true;
  }
  const initialRooms: Record<string, { name: string; type: string }> = {};
  for (const [id, room] of Object.entries(imported.document.rooms)) {
    initialRooms[id] = { name: room.name, type: room.type };
  }
  const applyRoomOverrides = (
    overrides?: Record<string, { name?: string; type?: string }> | null,
  ) => {
    if (!overrides) return;
    for (const [id, edit] of Object.entries(overrides)) {
      const room = imported.document.rooms[id];
      if (!room) continue;
      imported.document.rooms[id] = {
        ...room,
        ...(edit.name !== undefined ? { name: edit.name } : {}),
        ...(edit.type !== undefined ? { type: edit.type } : {}),
      };
    }
  };
  applyRoomOverrides(input.saved?.rooms);
  applyRoomOverrides(input.roomEdits);
  const base = withoutFurniture(imported.document);
  const composed = composeWithSeedDisposition(base, input.saved);
  return new Draft(
    base,
    composed.document,
    composed.seedDisposition,
    input.version,
    imported.issues.map((issue) => issue.message),
    input.structureSnapshotId,
    initialRooms,
    structureModified,
  );
}

const MAX_HISTORY_STEPS = 30;
const MIN_SCALE_SIDE = 200;

class Draft implements LayoutDraft {
  readonly importIssues: readonly string[];
  readonly structureSnapshotId: string;
  private preview: PlanDocument;
  private regionCache: { document: PlanDocument; rooms: ReturnType<typeof regions> } | null = null;
  private base: ReturnType<typeof withoutFurniture>;
  private readonly initialRooms: Record<string, { name: string; type: string }>;
  private versionValue: number | null;
  private disposition: SeedDisposition;
  private structureDirty: boolean;
  private readonly history: {
    base: ReturnType<typeof withoutFurniture>;
    preview: PlanDocument;
    structureDirty: boolean;
  }[] = [];
  private nextUserIdSeq = 1;
  /** 每件家具的缩放下限；只降不升，薄件放大后仍可缩回原尺寸。 */
  private readonly scaleFloors = new Map<string, { width: number; depth: number }>();

  constructor(
    base: ReturnType<typeof withoutFurniture>,
    preview: PlanDocument,
    disposition: SeedDisposition,
    version: number | null,
    importIssues: readonly string[],
    structureSnapshotId: string,
    initialRooms: Record<string, { name: string; type: string }>,
    structureModified = false,
  ) {
    this.base = base;
    this.preview = preview;
    this.disposition = disposition;
    this.versionValue = version;
    this.importIssues = importIssues;
    this.structureSnapshotId = structureSnapshotId;
    this.initialRooms = initialRooms;
    this.structureDirty = structureModified;
  }

  get document(): PlanDocument {
    return this.preview;
  }

  get version(): number | null {
    return this.versionValue;
  }

  get seedDisposition(): SeedDisposition {
    return this.disposition;
  }

  get structureModified(): boolean {
    return this.structureDirty;
  }

  furnitureAt(point: Point): string | null {
    let best: { id: string; area: number } | null = null;
    for (const [id, item] of Object.entries(this.preview.furniture)) {
      if (!contains(box(item.x, item.y, item.width, item.depth, item.rotation), point)) continue;
      const area = item.width * item.depth;
      if (!best || area < best.area) best = { id, area };
    }
    return best?.id ?? null;
  }

  roomAt(point: Point): string | null {
    return this.rooms().find((room) => contains(room.polygon, point))?.id ?? null;
  }

  wallAt(point: Point, tolerance?: number): string | null {
    return findWallAt(this.preview, point, tolerance);
  }

  snapWallPoint(point: Point, anchor?: Point): WallSnapResult {
    return computeWallSnap(this.preview, point, anchor);
  }

  wallOpenings(wallId: string): string[] {
    return Object.entries(this.preview.openings)
      .filter(([, opening]) => opening.wallId === wallId)
      .map(([id]) => id);
  }

  addWall(a: Point, b: Point, options?: WallAddOptions): string | null {
    const result = addWallToDocument(this.preview, a, b, options);
    if (!result) return null;
    this.pushHistory();
    this.applyStructure(result.document);
    return result.wallId;
  }

  updateWall(id: string, patch: WallUpdatePatch): string | null {
    const result = updateWallInDocument(this.preview, id, patch);
    if (!result) return null;
    this.pushHistory();
    this.applyStructure(result.document);
    return result.wallId;
  }

  moveWall(id: string, offsetMm: number): string | null {
    const result = moveWallInDocument(this.preview, id, offsetMm);
    if (!result) return null;
    this.pushHistory();
    this.applyStructure(result.document);
    return result.wallId;
  }

  moveWallEndpoint(id: string, endpoint: "a" | "b", point: Point): string | null {
    const result = moveWallEndpointInDocument(this.preview, id, endpoint, point);
    if (!result) return null;
    this.pushHistory();
    this.applyStructure(result.document);
    return result.wallId;
  }

  removeWall(id: string): boolean {
    const result = removeWallFromDocument(this.preview, id);
    if (!result) return false;
    this.pushHistory();
    this.applyStructure(result.document);
    return true;
  }

  canUndo(): boolean {
    return this.history.length > 0;
  }

  undo(): boolean {
    const snapshot = this.history.pop();
    if (!snapshot) return false;
    this.base = snapshot.base;
    this.preview = snapshot.preview;
    this.structureDirty = snapshot.structureDirty;
    this.regionCache = null;
    return true;
  }

  categories(): { id: string; label: string }[] {
    return Object.entries(catalog.categories).map(([id, category]) => ({ id, label: category.label }));
  }

  add(
    categoryId: string,
    point: Point,
    options?: {
      width?: number;
      depth?: number;
      height?: number;
      rotation?: number;
      presetId?: string;
    },
  ): string | null {
    const category = catalog.categories[categoryId];
    if (!category || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return null;
    if (!this.roomAt(point)) return null;
    const defaultSize = category.sizes[0];
    if (!defaultSize) return null;
    const width =
      options?.width !== undefined && Number.isFinite(options.width) && options.width > 0
        ? Math.round(options.width)
        : defaultSize[0];
    const depth =
      options?.depth !== undefined && Number.isFinite(options.depth) && options.depth > 0
        ? Math.round(options.depth)
        : defaultSize[1];
    const height =
      options?.height !== undefined && Number.isFinite(options.height) && options.height > 0
        ? Math.round(options.height)
        : defaultSize[2] ?? 800;
    const rotationRaw =
      options?.rotation !== undefined && Number.isFinite(options.rotation) ? options.rotation : 0;
    const rotation = ((rotationRaw % 360) + 360) % 360;
    const presetId = options?.presetId || presets(categoryId)[0]?.id || `${categoryId}-1`;
    const id = this.allocateUserId(categoryId);
    this.preview.furniture[id] = {
      categoryId,
      presetId,
      x: Math.round(point.x),
      y: Math.round(point.y),
      rotation,
      width,
      depth,
      height,
      locked: false,
      origin: "user",
    };
    return id;
  }

  duplicate(id: string): string | null {
    const item = this.preview.furniture[id];
    if (!item) return null;
    const originRoomId = this.roomAt(item);
    if (!originRoomId) return null;

    let candidate: Point | null = null;
    for (const [dx, dy] of DUPLICATE_OFFSETS) {
      const pt = { x: item.x + dx, y: item.y + dy };
      if (this.roomAt(pt) === originRoomId) {
        candidate = pt;
        break;
      }
    }
    if (!candidate) {
      for (const [dx, dy] of DUPLICATE_OFFSETS) {
        const pt = { x: item.x + dx, y: item.y + dy };
        if (this.roomAt(pt)) {
          candidate = pt;
          break;
        }
      }
    }
    if (!candidate) return null;
    return this.add(item.categoryId, candidate, {
      width: item.width,
      depth: item.depth,
      height: item.height,
      rotation: item.rotation,
      presetId: item.presetId,
    });
  }

  replace(
    id: string,
    target: {
      categoryId: string;
      presetId?: string;
      width?: number;
      depth?: number;
      height?: number;
    },
  ): boolean {
    const item = this.preview.furniture[id];
    if (!item) return false;
    const categoryId = target.categoryId.trim();
    if (!categoryId) return false;
    const fallbackPreset = presets(categoryId)[0];
    const fallbackSize = catalog.categories[categoryId]?.sizes[0];
    const width =
      target.width !== undefined && Number.isFinite(target.width) && target.width > 0
        ? Math.round(target.width)
        : (fallbackSize?.[0] ?? item.width);
    const depth =
      target.depth !== undefined && Number.isFinite(target.depth) && target.depth > 0
        ? Math.round(target.depth)
        : (fallbackSize?.[1] ?? item.depth);
    const height =
      target.height !== undefined && Number.isFinite(target.height) && target.height > 0
        ? Math.round(target.height)
        : (fallbackSize?.[2] ?? item.height);
    const presetId = target.presetId?.trim() || fallbackPreset?.id || item.presetId;
    if (
      item.categoryId === categoryId &&
      item.presetId === presetId &&
      item.width === width &&
      item.depth === depth &&
      item.height === height
    ) {
      return false;
    }
    this.pushHistory();
    this.edit(id, (furniture) => {
      furniture.categoryId = categoryId;
      furniture.presetId = presetId;
      furniture.width = width;
      furniture.depth = depth;
      furniture.height = height;
    });
    return true;
  }

  move(id: string, x: number, y: number): void {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    this.edit(id, (item) => {
      item.x = x;
      item.y = y;
    });
  }

  rotate(id: string, degrees: number): void {
    if (!Number.isFinite(degrees)) return;
    this.edit(id, (item) => {
      item.rotation = ((item.rotation + degrees) % 360 + 360) % 360;
    });
  }

  remove(id: string): void {
    const item = this.preview.furniture[id];
    if (!item) return;
    const roomId = this.roomAt(item);
    delete this.preview.furniture[id];
    if (!isWallMounted(item)) this.releaseIfEmpty(roomId);
  }

  renameRoom(id: string, name: string, type: string): void {
    const trimmedName = name.trim();
    const trimmedType = type.trim();
    if (!trimmedName || !trimmedType) return;
    const previewRoom = this.preview.rooms[id];
    const baseRoom = this.base.rooms[id];
    if (!previewRoom || !baseRoom) return;
    if (previewRoom.name === trimmedName && previewRoom.type === trimmedType) return;
    this.base.rooms[id] = { ...baseRoom, name: trimmedName, type: trimmedType };
    this.preview.rooms[id] = { ...previewRoom, name: trimmedName, type: trimmedType };
    this.regionCache = null;
  }

  sizeOptions(id: string): { width: number; depth: number; height: number }[] {
    const item = this.preview.furniture[id];
    if (!item) return [];
    const sizes = catalog.categories[item.categoryId]?.sizes ?? [];
    // 目录原始顺序多为「大→小」，这里按占地面积升序，保证缩小=-1、放大=+1。
    return sizes
      .map((size) => ({
        width: size[0],
        depth: size[1],
        height: size[2] ?? item.height,
      }))
      .sort((a, b) => a.width * a.depth - b.width * b.depth || a.width - b.width);
  }

  resize(id: string, step: 1 | -1): void {
    const item = this.preview.furniture[id];
    if (!item) return;
    const options = this.sizeOptions(id);
    if (options.length < 2) return;
    const area = item.width * item.depth;
    let index = options.findIndex((size) => size.width === item.width && size.depth === item.depth);
    if (index < 0) {
      // 不在目录中：放大跳到面积刚好比当前大的一档，缩小反之。
      if (step > 0) {
        index = options.findIndex((size) => size.width * size.depth > area);
        if (index < 0) return;
      } else {
        index = -1;
        for (let i = options.length - 1; i >= 0; i -= 1) {
          if (options[i].width * options[i].depth < area) {
            index = i;
            break;
          }
        }
        if (index < 0) return;
      }
    } else {
      index += step;
      if (index < 0 || index >= options.length) return;
    }
    const next = options[index];
    if (!next || (next.width === item.width && next.depth === item.depth)) return;
    this.setSize(id, next.width, next.depth, next.height);
  }

  setSize(id: string, width: number, depth: number, height?: number): void {
    const item = this.preview.furniture[id];
    if (!item || !Number.isFinite(width) || !Number.isFinite(depth) || width <= 0 || depth <= 0) return;
    const nextWidth = Math.round(width);
    const nextDepth = Math.round(depth);
    const nextHeight = height === undefined ? item.height : Math.round(height);
    if (nextWidth === item.width && nextDepth === item.depth && nextHeight === item.height) return;
    this.edit(id, (furniture) => {
      furniture.width = nextWidth;
      furniture.depth = nextDepth;
      furniture.height = nextHeight;
    });
  }

  scaleTo(
    id: string,
    width: number,
    depth: number,
    mode: "proportional" | "free" = "proportional",
  ): void {
    const item = this.preview.furniture[id];
    if (!item || !Number.isFinite(width) || !Number.isFinite(depth) || width <= 0 || depth <= 0) return;
    let w = width;
    let d = depth;
    const min = this.minSize(id);
    const maxSide = 8000;
    if (mode === "free") {
      w = Math.max(min.width, Math.min(maxSide, w));
      d = Math.max(min.depth, Math.min(maxSide, d));
    } else {
      const lift = Math.max(1, min.width / w, min.depth / d);
      w *= lift;
      d *= lift;
      const long = Math.max(w, d);
      if (long > maxSide) {
        const shrink = maxSide / long;
        w *= shrink;
        d *= shrink;
      }
    }
    w = Math.round(w);
    d = Math.round(d);
    if (w === item.width && d === item.depth) return;
    this.edit(id, (furniture) => {
      furniture.width = w;
      furniture.depth = d;
    });
  }

  minSize(id: string): { width: number; depth: number } {
    const item = this.preview.furniture[id];
    if (!item) return { width: MIN_SCALE_SIDE, depth: MIN_SCALE_SIDE };
    // 换款后尺寸基准随之改变，不沿用旧款的下限。
    const key = `${id}:${item.categoryId}:${item.presetId}`;
    const known = this.scaleFloors.get(key);
    const floor = {
      width: Math.min(known?.width ?? MIN_SCALE_SIDE, item.width),
      depth: Math.min(known?.depth ?? MIN_SCALE_SIDE, item.depth),
    };
    this.scaleFloors.set(key, floor);
    return { ...floor };
  }

  /** 保存整套房型当前画布上的全部家具与已修改空间名，供小程序原样消费。 */
  seed(): PlanLayoutSeed {
    const furniture: PlanLayoutSeed["furniture"] = {};
    for (const [id, item] of Object.entries(this.preview.furniture)) {
      furniture[id] = clone(item);
    }
    const rooms: Record<string, { name: string; type: string }> = {};
    for (const [id, room] of Object.entries(this.preview.rooms)) {
      const initial = this.initialRooms[id];
      if (!initial || room.name !== initial.name || room.type !== initial.type) {
        rooms[id] = { name: room.name, type: room.type };
      }
    }
    return {
      schemaVersion: 1,
      catalogVersion: this.base.catalogVersion,
      generatorVersion: this.base.generatorVersion,
      furniture,
      ...(Object.keys(rooms).length > 0 ? { rooms } : {}),
      ...(this.structureDirty
        ? {
            structure: {
              nodes: clone(this.preview.nodes),
              walls: clone(this.preview.walls),
              openings: clone(this.preview.openings),
              rooms: clone(this.preview.rooms),
            },
          }
        : {}),
    };
  }

  commitPreview(): { seed: PlanLayoutSeed; preview: PlanDocument } {
    const seed = this.seed();
    const preview = composeWithSeedDisposition(this.base, Object.keys(seed.furniture).length > 0 ? seed : null).document;
    return { seed, preview };
  }

  acknowledge(version: number | null, preview: PlanDocument): void {
    this.versionValue = version;
    this.preview = clone(preview);
    this.disposition = Object.keys(this.preview.furniture).length > 0 ? "applied" : "absent";
  }

  private edit(id: string, apply: (item: Furniture) => void): void {
    const item = this.preview.furniture[id];
    if (!item) return;
    const before = this.roomAt(item);
    const wallMounted = isWallMounted(item);
    apply(item);
    item.origin = "user";
    if (!wallMounted) this.releaseIfEmpty(before);
  }

  /** 某间房间地面家具被清空时，用其余种子 + 自动布局把该间补回，避免留下空房；墙饰不算，且原样保留。 */
  private releaseIfEmpty(roomId: string | null): void {
    if (!roomId || this.furnitureIn(roomId).some(([, item]) => !isWallMounted(item))) return;
    const seed = this.seed();
    const composed = composeWithSeedDisposition(this.base, Object.keys(seed.furniture).length > 0 ? seed : null);
    this.preview = composed.document;
    this.disposition = composed.seedDisposition;
  }

  private furnitureIn(roomId: string): [string, Furniture][] {
    return Object.entries(this.preview.furniture).filter(([, item]) => this.roomAt(item) === roomId);
  }

  private allocateUserId(categoryId: string): string {
    while (true) {
      const candidate = `user-${categoryId}-${this.nextUserIdSeq}`;
      this.nextUserIdSeq += 1;
      if (!RESERVED_FURNITURE_IDS.has(candidate) && !(candidate in this.preview.furniture)) {
        return candidate;
      }
    }
  }

  private pushHistory(): void {
    this.history.push({
      base: clone(this.base),
      preview: clone(this.preview),
      structureDirty: this.structureDirty,
    });
    if (this.history.length > MAX_HISTORY_STEPS) {
      this.history.shift();
    }
  }

  private applyStructure(nextDocument: PlanDocument): void {
    const preservedFurniture = clone(this.preview.furniture);
    const nextBase = withoutFurniture(nextDocument);
    const nextPreview = clone(nextDocument);
    nextPreview.furniture = preservedFurniture;
    this.base = nextBase;
    this.preview = nextPreview;
    this.structureDirty = true;
    this.regionCache = null;
  }

  private rooms(): ReturnType<typeof regions> {
    if (this.regionCache?.document !== this.preview) {
      this.regionCache = { document: this.preview, rooms: regions(this.preview) };
    }
    return this.regionCache.rooms;
  }
}
