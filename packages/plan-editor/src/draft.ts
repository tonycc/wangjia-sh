import type { components } from "@tonycc/api-client";
import { composeWithSeedDisposition, withoutFurniture, type SeedDisposition } from "./compose";
import { add, box, contains, distance, type MultiPolygon } from "./internal/geometry";
import { freeCenters, nearestCenter, type Footprint } from "./internal/floor-place";
import { importStructure } from "./internal/import";
import { catalog } from "./internal/layout";
import { isWallMounted } from "./internal/floor-items";
import { furnitureStyle } from "./internal/styles";
import { clone, type Furniture, type Point } from "./internal/model";
import { wallMaterials } from "./internal/materials";
import { presets } from "./internal/presets";
import { regions } from "./internal/projection";
import { floorObstacles, normalize } from "./internal/topology";
import {
  MIN_WALL_MOUNT_WIDTH_MM,
  adjacentOnFace,
  defaultElevation,
  mountOnFace,
  mountedFace,
  nearestWallFace,
  reachOnFace,
  wallFaces,
  wallMountIssues as findWallMountIssues,
  type WallFace,
  type WallMountIssue,
} from "./internal/wall-mount";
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

const DUPLICATE_GAP_MM = 100;
const MAX_FREE_CACHE = 200;
const EDGE_NUDGES: readonly Point[] = [-1, 0, 1].flatMap((x) => [-1, 0, 1].map((y) => ({ x, y })));
// 窗帘常比窗洞所在的凹位或墙面略宽：可沿窗左右让位，离窗超过此距离时保留在原处。
const CURTAIN_SHIFT_MM = 200;
const isCurtain = (item: Pick<Furniture, "categoryId">): boolean => item.categoryId === "curtain";

type FloorItem = Footprint & Pick<Furniture, "categoryId">;
type PlanDocument = components["schemas"]["PlanDocument"];
type PlanLayoutSeed = components["schemas"]["PlanLayoutSeed"];
type StructureSnapshot = components["schemas"]["StructureSnapshot"];
type RoomOverride = components["schemas"]["PlanRoomOverride"];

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
  /** 撤销最近一次改墙或换款；此后对家具和房间的其他修改保留。 */
  undo(): boolean;
  categories(): { id: string; label: string }[];
  /** 在指定房间内坐标添加一件家具，返回新建家具 ID；碰到墙时移到最近的空处，落点不在房间内、房间放不下或品类无效时返回 null。墙饰自动贴到附近墙面。 */
  add(
    categoryId: string,
    point: Point,
    options?: {
      width?: number;
      depth?: number;
      height?: number;
      rotation?: number;
      presetId?: string;
      /** 离地高度（毫米），仅墙饰有效；缺省取类目默认值。 */
      elevation?: number;
    },
  ): string | null;
  /** 复制一件已有家具到同房间（或有效房间）内安全偏移处，返回新建家具 ID。墙饰沿墙错开一个自身宽度。 */
  duplicate(id: string): string | null;
  /** 原地更换家具款式/品类与尺寸，保留朝向 rotation 与墙饰离地高度，支持撤销；碰到墙时移开，房间放不下则不更换并返回 false。 */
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
  /** 移动家具；落地家具碰到墙时停在墙边。 */
  move(id: string, x: number, y: number): void;
  /** 预览落地家具移到该点时的实际位置；没有地方放得下时返回 null。 */
  moveTarget(id: string, point: Point): Point | null;
  /** 预览落地家具添加到该点时的实际位置；点不在房间内或该房间放不下时返回 null。 */
  placeAt(point: Point, item: Footprint & { categoryId: string }): Point | null;
  /** 旋转家具，碰到墙时移开；房间放不下则不旋转并返回 false。墙饰朝向由所在墙决定，调用无效。 */
  rotate(id: string, degrees: number): boolean;
  /** 设置墙饰离地高度（毫米）；缺省恢复类目默认值，非墙饰无效。 */
  setElevation(id: string, elevation?: number): void;
  /** 预览墙饰在该点的贴墙位置与朝向；附近没有实体墙时返回 null。 */
  wallMountAt(point: Point, size: { width: number; depth: number }): { x: number; y: number; rotation: number } | null;
  /** 墙饰的未靠墙、与门窗冲突、超出墙面与互相重叠问题，按当前文档实时计算。 */
  wallMountIssues(): WallMountIssue[];
  remove(id: string): void;
  /** 修改指定房间的名称与用途（如卧室改为书房），同步更新底稿与当前画布。 */
  renameRoom(id: string, name: string, type: string): void;
  /** 更换整间房的墙面材质，null 恢复默认；不计入撤销记录。 */
  setRoomWall(id: string, materialId: string | null): void;
  /** 按家具目录尺码阶梯放大/缩小；无更多档位时保持不变。 */
  resize(id: string, step: 1 | -1): void;
  /** 设为指定宽深（毫米），用于目录尺码选择；碰到墙时移开，房间放不下则不改并返回 false。 */
  setSize(id: string, width: number, depth: number, height?: number): boolean;
  /** 缩放至指定宽深（毫米），碰到墙时同 setSize；proportional 等比夹紧，free 按双轴独立夹紧。墙饰只改宽度，厚度固定。 */
  scaleTo(id: string, width: number, depth: number, mode?: "proportional" | "free"): boolean;
  /**
   * 拖动墙饰一端改宽度，另一端保持不动，且不超出墙面。
   * edge 为 1 表示局部 +X 端，-1 表示 -X 端；from 为拖动开始时的中心与宽度。
   */
  dragWallEdge(id: string, edge: 1 | -1, width: number, from: { x: number; y: number; width: number }): void;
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
  /** 确认页改过的空间属性，在自动布局前写回。 */
  roomEdits?: Record<string, Partial<RoomOverride>>;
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
  const initialRooms: Record<string, RoomOverride> = {};
  for (const [id, room] of Object.entries(imported.document.rooms)) {
    initialRooms[id] = roomOverride(room);
  }
  const applyRoomOverrides = (overrides?: Record<string, Partial<RoomOverride>> | null) => {
    if (!overrides) return;
    for (const [id, edit] of Object.entries(overrides)) {
      const room = imported.document.rooms[id];
      if (!room) continue;
      imported.document.rooms[id] = {
        ...room,
        ...(edit.name !== undefined ? { name: edit.name } : {}),
        ...(edit.type !== undefined ? { type: edit.type } : {}),
        ...(edit.wallMaterialId !== undefined ? { wallMaterialId: edit.wallMaterialId ?? undefined } : {}),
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
const SAME_POSITION_MM = 0.01;
const MIN_SCALE_SIDE = 200;
const MAX_SCALE_SIDE = 8000;
const MAX_ELEVATION_MM = 4000;

/** 一次可撤销的操作，只记录它改动的部分。 */
type HistoryStep =
  | {
      kind: "structure";
      base: ReturnType<typeof withoutFurniture>;
      preview: ReturnType<typeof withoutFurniture>;
      structureDirty: boolean;
      /** 操作完成时的房间，用来识别之后的修改。 */
      roomsAfter: PlanDocument["rooms"];
      /** 此后房间被清空时自动补入的家具。 */
      filled: Record<string, Furniture>;
    }
  | {
      kind: "replace";
      id: string;
      before: Furniture;
      after: Furniture;
      /** 这次换款清空房间时自动补入的家具。 */
      filled: Record<string, Furniture>;
      /** 换款后因缩放产生的位移，不算用户移动。 */
      shift: Point;
    };

type StructureStep = Extract<HistoryStep, { kind: "structure" }>;
type ReplaceStep = Extract<HistoryStep, { kind: "replace" }>;

class Draft implements LayoutDraft {
  readonly importIssues: readonly string[];
  readonly structureSnapshotId: string;
  private preview: PlanDocument;
  private regionCache: { document: PlanDocument; rooms: ReturnType<typeof regions>; faces?: WallFace[]; obstacles?: MultiPolygon[]; free?: Map<string, MultiPolygon> } | null = null;
  private base: ReturnType<typeof withoutFurniture>;
  private readonly initialRooms: Record<string, RoomOverride>;
  private versionValue: number | null;
  private disposition: SeedDisposition;
  private structureDirty: boolean;
  private history: HistoryStep[] = [];
  private nextUserIdSeq = 1;
  /** 每件家具的缩放下限；只降不升，薄件放大后仍可缩回原尺寸。 */
  private readonly scaleFloors = new Map<string, { width: number; depth: number }>();
  /** 变大或旋转后被墙推开前的中心；placed 与当前位置一致时才有效，缩回或转回后据此复位。 */
  private readonly centers = new Map<string, { origin: Point; placed: Point }>();

  constructor(
    base: ReturnType<typeof withoutFurniture>,
    preview: PlanDocument,
    disposition: SeedDisposition,
    version: number | null,
    importIssues: readonly string[],
    structureSnapshotId: string,
    initialRooms: Record<string, RoomOverride>,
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
    this.applyStructure(result.document);
    return result.wallId;
  }

  updateWall(id: string, patch: WallUpdatePatch): string | null {
    const result = updateWallInDocument(this.preview, id, patch);
    if (!result) return null;
    this.applyStructure(result.document);
    return result.wallId;
  }

  moveWall(id: string, offsetMm: number): string | null {
    const result = moveWallInDocument(this.preview, id, offsetMm);
    if (!result) return null;
    this.applyStructure(result.document);
    return result.wallId;
  }

  moveWallEndpoint(id: string, endpoint: "a" | "b", point: Point): string | null {
    const result = moveWallEndpointInDocument(this.preview, id, endpoint, point);
    if (!result) return null;
    this.applyStructure(result.document);
    return result.wallId;
  }

  removeWall(id: string): boolean {
    const result = removeWallFromDocument(this.preview, id);
    if (!result) return false;
    this.applyStructure(result.document);
    return true;
  }

  canUndo(): boolean {
    return this.history.length > 0;
  }

  undo(): boolean {
    const step = this.history.pop();
    if (!step) return false;
    if (step.kind === "structure") this.undoStructure(step);
    else this.undoReplace(step);
    this.regionCache = null;
    return true;
  }

  categories(): { id: string; label: string }[] {
    return Object.entries(catalog.categories)
      .filter(([, category]) => !category.hidden)
      .map(([id, category]) => ({ id, label: category.label }));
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
      elevation?: number;
    },
  ): string | null {
    const category = catalog.categories[categoryId];
    if (!category || !Number.isFinite(point.x) || !Number.isFinite(point.y)) return null;
    const wallMounted = isWallMounted({ categoryId });
    if (!wallMounted && !this.roomAt(point)) return null;
    // 选了目录款式时，未指定的尺寸取款式自身尺寸。
    const style = options?.presetId ? furnitureStyle({ categoryId, presetId: options.presetId }) : undefined;
    const defaultSize = style ? [style.width, style.depth, style.height] : category.sizes[0];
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
    const item: Furniture = {
      categoryId,
      presetId,
      x: wallMounted ? point.x : Math.round(point.x),
      y: wallMounted ? point.y : Math.round(point.y),
      rotation,
      width,
      depth,
      height,
      locked: false,
      origin: "user",
    };
    if (wallMounted) {
      item.elevation = normalizeElevation(options?.elevation, categoryId);
      // 允许点在墙体上：贴墙后落入房间即可。
      this.mount(item, null);
      if (!this.roomAt(item)) return null;
    }
    if (!wallMounted) {
      const spot = this.placeAt(item, item);
      if (!spot) return null;
      Object.assign(item, spot);
    }
    const id = this.allocateUserId(categoryId);
    this.preview.furniture[id] = item;
    return id;
  }

  duplicate(id: string): string | null {
    const item = this.preview.furniture[id];
    if (!item) return null;
    const originRoomId = this.roomAt(item);
    if (!originRoomId) return null;
    const face = isWallMounted(item) ? mountedFace(this.faces(), item) : null;
    if (face) {
      const others = Object.values(this.preview.furniture).filter((other) => other !== item);
      const spot = adjacentOnFace(face, item, others, this.faces());
      const copy: Furniture = { ...clone(item), ...spot, locked: false, origin: "user" };
      this.mount(copy, face);
      const copyId = this.allocateUserId(item.categoryId);
      this.preview.furniture[copyId] = copy;
      return copyId;
    }

    const spots = DUPLICATE_OFFSETS.flatMap(([dx, dy]) => {
      const point = { x: item.x + dx, y: item.y + dy };
      const spot = this.placeAt(point, item);
      return spot ? [spot] : [];
    });
    const inRoom = spots.filter((spot) => this.roomAt(spot) === originRoomId);
    // 靠墙时可能被推回原处，优先取能与原件错开的位置。
    const candidate = inRoom.find((spot) => distance(spot, item) >= DUPLICATE_GAP_MM) ?? inRoom[0] ?? spots[0];
    if (!candidate) return null;
    return this.add(item.categoryId, candidate, {
      width: item.width,
      depth: item.depth,
      height: item.height,
      rotation: item.rotation,
      presetId: item.presetId,
      elevation: item.elevation ?? undefined,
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
    const targetStyle = target.presetId ? furnitureStyle({ categoryId, presetId: target.presetId.trim() }) : undefined;
    const fallbackSize = targetStyle
      ? [targetStyle.width, targetStyle.depth, targetStyle.height]
      : catalog.categories[categoryId]?.sizes[0];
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
    const known = new Set(Object.keys(this.preview.furniture));
    const step: ReplaceStep = { kind: "replace", id, before: clone(item), after: item, filled: {}, shift: { x: 0, y: 0 } };
    const history = this.history;
    this.history = [...history];
    this.pushHistory(step);
    const fits = this.edit(id, (furniture) => {
      const wasWallMounted = isWallMounted(furniture);
      if (!isWallMounted({ categoryId })) delete furniture.elevation;
      else if (!wasWallMounted) furniture.elevation = defaultElevation(categoryId);
      furniture.categoryId = categoryId;
      furniture.presetId = presetId;
      furniture.width = width;
      furniture.depth = depth;
      furniture.height = height;
    });
    if (!fits) {
      this.history = history;
      return false;
    }
    step.after = clone(this.preview.furniture[id]);
    step.filled = clone(Object.fromEntries(Object.entries(this.preview.furniture).filter(([other]) => !known.has(other))));
    step.shift = { x: 0, y: 0 };
    return true;
  }

  move(id: string, x: number, y: number): void {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    this.edit(id, (item) => {
      item.x = x;
      item.y = y;
    }, "move");
  }

  moveTarget(id: string, point: Point): Point | null {
    const item = this.preview.furniture[id];
    return item ? this.settleMove(point, item, this.roomAt(item)) : null;
  }

  placeAt(point: Point, item: FloorItem): Point | null {
    const roomId = this.roomAt(point);
    return roomId ? this.settleIn(roomId, point, item) : null;
  }

  rotate(id: string, degrees: number): boolean {
    const current = this.preview.furniture[id];
    if (!Number.isFinite(degrees) || !current || isWallMounted(current)) return true;
    return this.edit(id, (item) => {
      item.rotation = ((item.rotation + degrees) % 360 + 360) % 360;
    });
  }

  setElevation(id: string, elevation?: number): void {
    const current = this.preview.furniture[id];
    if (!current || !isWallMounted(current)) return;
    const next = normalizeElevation(elevation, current.categoryId);
    if (next === current.elevation) return;
    this.edit(id, (item) => {
      item.elevation = next;
    });
  }

  wallMountAt(point: Point, size: { width: number; depth: number }): { x: number; y: number; rotation: number } | null {
    const face = nearestWallFace(this.faces(), point, size.depth, this.roomAt(point));
    return face && mountOnFace(face, { ...point, ...size });
  }

  wallMountIssues(): WallMountIssue[] {
    return Object.values(this.preview.furniture).some(isWallMounted)
      ? findWallMountIssues(this.preview, this.faces())
      : [];
  }

  remove(id: string): void {
    const item = this.preview.furniture[id];
    if (!item) return;
    const roomId = this.roomAt(item);
    delete this.preview.furniture[id];
    // 家具已删除，它的换款无从撤销。
    this.history = this.history.filter((step) => step.kind !== "replace" || step.id !== id);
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

  setRoomWall(id: string, materialId: string | null): void {
    const room = this.preview.rooms[id];
    if (!room || (room.wallMaterialId ?? null) === materialId) return;
    if (materialId !== null && !wallMaterials.some((material) => material.id === materialId)) return;
    this.applyRoomWall(id, materialId);
    this.regionCache = null;
  }

  sizeOptions(id: string): { width: number; depth: number; height: number }[] {
    const item = this.preview.furniture[id];
    if (!item) return [];
    // 款式只有自己的尺寸：品类尺码属于其他造型（转角沙发不能换成直排沙发的尺码）。
    const style = furnitureStyle(item);
    const sizes = style ? [[style.width, style.depth, style.height]] : catalog.categories[item.categoryId]?.sizes ?? [];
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

  setSize(id: string, width: number, depth: number, height?: number): boolean {
    const item = this.preview.furniture[id];
    if (!item || !Number.isFinite(width) || !Number.isFinite(depth) || width <= 0 || depth <= 0) return true;
    const nextWidth = Math.round(width);
    const nextDepth = isWallMounted(item) ? item.depth : Math.round(depth);
    const nextHeight = height === undefined ? item.height : Math.round(height);
    if (nextWidth === item.width && nextDepth === item.depth && nextHeight === item.height) return true;
    return this.edit(id, (furniture) => {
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
  ): boolean {
    const item = this.preview.furniture[id];
    if (!item || !Number.isFinite(width) || !Number.isFinite(depth) || width <= 0 || depth <= 0) return true;
    let w = width;
    let d = depth;
    const min = this.minSize(id);
    const maxSide = MAX_SCALE_SIDE;
    if (isWallMounted(item)) {
      w = Math.max(min.width, Math.min(maxSide, w));
      d = item.depth;
    } else if (mode === "free") {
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
    if (!isWallMounted(item)) d = Math.round(d);
    if (w === item.width && d === item.depth) return true;
    return this.edit(id, (furniture) => {
      furniture.width = w;
      furniture.depth = d;
    });
  }

  dragWallEdge(id: string, edge: 1 | -1, width: number, from: { x: number; y: number; width: number }): void {
    const item = this.preview.furniture[id];
    if (!item || !isWallMounted(item) || !Number.isFinite(width)) return;
    const angle = item.rotation * Math.PI / 180;
    const outward = { x: Math.cos(angle) * edge, y: Math.sin(angle) * edge };
    const fixed = { x: from.x - outward.x * from.width / 2, y: from.y - outward.y * from.width / 2 };
    const face = mountedFace(this.faces(), item);
    const limit = Math.min(MAX_SCALE_SIDE, face ? Math.floor(reachOnFace(face, fixed, outward) + 0.01) : MAX_SCALE_SIDE);
    const next = Math.round(Math.max(this.minSize(id).width, Math.min(limit, width)));
    if (next === item.width) return;
    this.edit(id, (furniture) => {
      furniture.width = next;
      furniture.x = fixed.x + outward.x * next / 2;
      furniture.y = fixed.y + outward.y * next / 2;
    }, "pinned");
  }

  minSize(id: string): { width: number; depth: number } {
    const item = this.preview.furniture[id];
    if (!item) return { width: MIN_SCALE_SIDE, depth: MIN_SCALE_SIDE };
    if (isWallMounted(item)) {
      return { width: Math.min(MIN_WALL_MOUNT_WIDTH_MM, item.width), depth: item.depth };
    }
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
    const rooms: Record<string, RoomOverride> = {};
    for (const [id, room] of Object.entries(this.preview.rooms)) {
      const initial = this.initialRooms[id];
      const next = roomOverride(room);
      if (
        !initial ||
        next.name !== initial.name ||
        next.type !== initial.type ||
        next.wallMaterialId !== initial.wallMaterialId
      ) {
        rooms[id] = next;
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
    this.history = this.history.filter((step) => step.kind !== "replace" || step.id in this.preview.furniture);
  }

  /**
   * 修改后墙饰重新贴墙，落地家具避开墙；房间放不下时还原并返回 false。
   * move 按新位置找墙或房间；pinned 仅用于墙饰，保持在原墙面并采用给定位置；resize 另按原中心复位。
   */
  private edit(id: string, apply: (item: Furniture) => void, mode: "resize" | "move" | "pinned" = "resize"): boolean {
    const item = this.preview.furniture[id];
    if (!item) return true;
    const before = this.roomAt(item);
    const previous = clone(item);
    const { x, y } = item;
    const wallMounted = isWallMounted(item);
    const face = wallMounted && mode !== "move" ? mountedFace(this.faces(), item) : null;
    apply(item);
    item.origin = "user";
    const known = this.centers.get(id);
    const restorable = mode === "resize" && wallMounted === isWallMounted(item) && (!wallMounted || face !== null);
    const origin = restorable && known?.placed.x === item.x && known.placed.y === item.y
      ? known.origin
      : { x: item.x, y: item.y };
    if (isWallMounted(item)) {
      Object.assign(item, origin);
      this.mount(item, face);
    } else if (mode === "move" || before) {
      const spot = mode === "move" ? this.settleMove(origin, item, before) : this.settleIn(before!, origin, item);
      const smaller = mode !== "move" && item.rotation === previous.rotation && item.width <= previous.width && item.depth <= previous.depth;
      if (spot) Object.assign(item, spot);
      else if (!smaller) {
        this.preview.furniture[id] = previous;
        return false;
      }
    }
    this.centers.set(id, { origin: mode === "move" && !isWallMounted(item) ? { x: item.x, y: item.y } : origin, placed: { x: item.x, y: item.y } });
    const step = this.lastReplace(id);
    if (step) step.shift = mode === "move" ? { x: 0, y: 0 } : { x: step.shift.x + item.x - x, y: step.shift.y + item.y - y };
    if (!wallMounted) this.releaseIfEmpty(before);
    return true;
  }

  /** 在指定房间内添加或修改落地家具时，离 point 最近、不碰墙的位置；放不下时返回 null，窗帘则留在原处。 */
  private settleIn(roomId: string, point: Point, item: FloorItem): Point | null {
    const spot = this.nearestIn([roomId], point, item);
    if (!isCurtain(item)) return spot;
    const angle = item.rotation * Math.PI / 180;
    const away = spot ? Math.abs((spot.y - point.y) * Math.cos(angle) - (spot.x - point.x) * Math.sin(angle)) : Infinity;
    return away <= CURTAIN_SHIFT_MM ? spot : { x: point.x, y: point.y };
  }

  /**
   * 落地家具移到 point 时的位置。point 在某间房内时移到那一间；那间放不下时留在原房间 home 内。
   * point 在墙里或户外时取最近的房间。原房间也放不下的，只有 point 进入放得下的房间才移动，窗帘则在房内跟随。
   */
  private settleMove(point: Point, item: FloorItem, home: string | null): Point | null {
    const target = this.roomAt(point);
    const inTarget = target && this.nearestIn([target], point, item);
    if (inTarget) return inTarget;
    const inHome = home && this.nearestIn([home], point, item);
    if (target) return inHome || (isCurtain(item) ? { x: point.x, y: point.y } : null);
    return inHome || !home ? this.nearestIn(this.rooms().map((room) => room.id), point, item) : null;
  }

  private nearestIn(roomIds: string[], point: Point, size: Footprint): Point | null {
    let best: Point | null = null;
    for (const roomId of roomIds) {
      const free = this.freeCenters(roomId, size);
      const spot = nearestCenter(free, point);
      if (!spot || (best && distance(best, point) <= distance(spot, point))) continue;
      // 恰好落在房间边线上时向内让 1mm，避免判为房间外。
      best = this.roomAt(spot) === roomId
        ? spot
        : EDGE_NUDGES.map((nudge) => add(spot, nudge)).find((p) => contains(free, p)) ?? spot;
    }
    return best;
  }

  private freeCenters(roomId: string, size: Footprint): MultiPolygon {
    const room = this.rooms().find(({ id }) => id === roomId);
    if (!room) return [];
    const cache = this.regionCache!;
    cache.obstacles ??= floorObstacles(this.preview);
    cache.free ??= new Map();
    const key = `${roomId}:${size.width}:${size.depth}:${size.rotation}`;
    let free = cache.free.get(key);
    if (!free) {
      free = freeCenters(room, cache.obstacles, size);
      if (cache.free.size >= MAX_FREE_CACHE) cache.free.clear();
      cache.free.set(key, free);
    }
    return free;
  }

  private lastReplace(id: string): ReplaceStep | undefined {
    for (let i = this.history.length - 1; i >= 0; i -= 1) {
      const step = this.history[i];
      if (step.kind === "replace" && step.id === id) return step;
    }
    return undefined;
  }

  /** 贴到指定墙面，未指定时取附近最近的墙面；附近没有墙则保持原位。 */
  private mount(item: Furniture, face: WallFace | null): void {
    const target = face ?? nearestWallFace(this.faces(), item, item.depth, this.roomAt(item));
    if (target) Object.assign(item, mountOnFace(target, item));
  }

  /** 某间房间地面家具被清空时，用其余种子 + 自动布局把该间补回，避免留下空房；墙饰不算，且原样保留。 */
  private releaseIfEmpty(roomId: string | null): void {
    if (!roomId || this.furnitureIn(roomId).some(([, item]) => !isWallMounted(item))) return;
    this.fillEmptyRooms();
  }

  /** 与保存时的补齐一致，但房间外的家具原样保留，由页面提示处理。 */
  private fillEmptyRooms(): void {
    const seed = this.seed();
    const composed = composeWithSeedDisposition(this.base, Object.keys(seed.furniture).length > 0 ? seed : null);
    const current = this.preview.furniture;
    const furniture = Object.fromEntries(Object.entries(current).filter(([, item]) => !this.roomAt(item)));
    const filled: Record<string, Furniture> = {};
    for (const [id, item] of Object.entries(composed.document.furniture)) {
      // 补入的家具可能沿用房间外那件的编号，需另取。
      let key = id;
      while (key in furniture) key += "-new";
      furniture[key] = item;
      if (key !== id || !(id in current)) filled[key] = item;
    }
    for (const step of this.history) {
      if (step.kind === "structure") Object.assign(step.filled, clone(filled));
    }
    this.preview = { ...composed.document, furniture };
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

  /** 底稿与画布一起改，重新生成家具时不丢失；恢复默认时去掉该字段。 */
  private applyRoomWall(id: string, materialId: string | null): void {
    for (const document of [this.base, this.preview]) {
      const room = document.rooms[id];
      if (!room) continue;
      const next = { ...room };
      if (materialId === null) delete next.wallMaterialId;
      else next.wallMaterialId = materialId;
      document.rooms[id] = next;
    }
  }

  private pushHistory(step: HistoryStep): void {
    this.history.push(step);
    if (this.history.length > MAX_HISTORY_STEPS) {
      this.history.shift();
    }
  }

  private applyStructure(nextDocument: PlanDocument): void {
    this.pushHistory({
      kind: "structure",
      base: clone(this.base),
      preview: withoutFurniture(this.preview),
      structureDirty: this.structureDirty,
      roomsAfter: clone(nextDocument.rooms),
      filled: {},
    });
    const preservedFurniture = clone(this.preview.furniture);
    const nextBase = withoutFurniture(nextDocument);
    const nextPreview = clone(nextDocument);
    nextPreview.furniture = preservedFurniture;
    this.base = nextBase;
    this.preview = nextPreview;
    this.structureDirty = true;
    this.regionCache = null;
  }

  /** 还原墙体与房间划分；家具不动，操作之后改过的房间属性保留。 */
  private undoStructure(step: StructureStep): void {
    const current = this.preview.rooms;
    const outlines = new Map(this.rooms().map((room) => [room.id, outlineKey(room)]));
    for (const { rooms } of [step.base, step.preview]) {
      for (const [id, room] of Object.entries(rooms)) {
        const now = current[id];
        const after = step.roomsAfter[id];
        if (!now || !after) continue;
        const next = { ...room };
        if (now.name !== after.name) next.name = now.name;
        if (now.type !== after.type) next.type = now.type;
        if ((now.wallMaterialId ?? null) !== (after.wallMaterialId ?? null)) {
          if (now.wallMaterialId) next.wallMaterialId = now.wallMaterialId;
          else delete next.wallMaterialId;
        }
        rooms[id] = next;
      }
    }
    this.base = step.base;
    this.preview = { ...step.preview, furniture: this.preview.furniture };
    this.structureDirty = step.structureDirty;
    // 为改动后的房间自动补入的家具不再适用；没有受影响的房间保持不动。
    const changed = this.rooms().filter((room) => outlines.get(room.id) !== outlineKey(room)).map((room) => room.id);
    this.removeFilled(step.filled, (item) => {
      const roomId = this.roomAt(item);
      return !roomId || changed.includes(roomId);
    });
    this.fillEmptyRooms();
  }

  private removeFilled(filled: Record<string, Furniture>, applies: (item: Furniture) => boolean = () => true): void {
    for (const [id, item] of Object.entries(filled)) {
      const kept = this.preview.furniture[id];
      if (kept && sameFurniture(kept, item) && applies(kept)) delete this.preview.furniture[id];
    }
  }

  /** 还原款式与尺寸；换款后移动、旋转过或改过离地高度的，保留现在的位置。 */
  private undoReplace({ id, before, after, filled, shift }: ReplaceStep): void {
    const now = this.preview.furniture[id];
    if (!now) return;
    const restored = clone(before);
    // 落地家具与墙饰互换时，位置不能通用，回到原位。
    if (isWallMounted(before) === isWallMounted(after)) {
      const x = now.x - shift.x, y = now.y - shift.y;
      if (Math.hypot(x - after.x, y - after.y) > SAME_POSITION_MM || now.rotation !== after.rotation) {
        Object.assign(restored, { x, y, rotation: now.rotation, origin: "user" });
        if (isWallMounted(restored)) this.mount(restored, mountedFace(this.faces(), now));
        else Object.assign(restored, this.placeAt(restored, restored));
        const earlier = this.lastReplace(id);
        if (earlier) earlier.shift = { x: 0, y: 0 };
      }
      if (now.elevation !== after.elevation) {
        Object.assign(restored, { elevation: now.elevation, origin: "user" });
      }
    }
    this.preview.furniture[id] = restored;
    this.removeFilled(filled);
    this.fillEmptyRooms();
  }

  private rooms(): ReturnType<typeof regions> {
    if (this.regionCache?.document !== this.preview) {
      this.regionCache = { document: this.preview, rooms: regions(this.preview) };
    }
    return this.regionCache.rooms;
  }

  private faces(): WallFace[] {
    const rooms = this.rooms();
    const cache = this.regionCache!;
    cache.faces ??= wallFaces(this.preview, rooms);
    return cache.faces;
  }
}

/** 房间轮廓的标识，与顶点的起点和顺序无关。 */
function outlineKey(room: ReturnType<typeof regions>[number]): string {
  return room.polygon.flat(2).map(([x, y]) => `${Math.round(x)},${Math.round(y)}`).sort().join(" ");
}

function sameFurniture(a: Furniture, b: Furniture): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]) as Set<keyof Furniture>;
  return [...keys].every((key) => (a[key] ?? null) === (b[key] ?? null));
}

/** 可单独保存的房间属性；未设置墙面时不带该字段。 */
function roomOverride(room: PlanDocument["rooms"][string]): RoomOverride {
  return {
    name: room.name,
    type: room.type,
    ...(room.wallMaterialId ? { wallMaterialId: room.wallMaterialId } : {}),
  };
}

function normalizeElevation(elevation: number | undefined, categoryId: string): number {
  return elevation !== undefined && Number.isFinite(elevation)
    ? Math.round(Math.max(0, Math.min(MAX_ELEVATION_MM, elevation)))
    : defaultElevation(categoryId);
}
