import type { components } from "@tonycc/api-client";
import { composeWithSeedDisposition, withoutFurniture, type SeedDisposition, type UnfurnishedPlan } from "./compose";
import { add, box, contains, distance, sub, type MultiPolygon } from "./internal/geometry";
import { freeCenters, nearestCenter, resizedCenter, toLocal, wallSides, type FixedSides, type Footprint } from "./internal/floor-place";
import { importStructure } from "./internal/import";
import { catalog, defaultLayout } from "./internal/layout";
import { isWallMounted } from "./internal/floor-items";
import { furnitureStyle } from "./internal/styles";
import { clone, type Furniture, type Point } from "./internal/model";
import { wallMaterials } from "./internal/materials";
import { presets } from "./internal/presets";
import { regions } from "./internal/projection";
import { floorObstacles, normalize } from "./internal/topology";
import { parseWallFaceKey, remapWallFaceMaterials } from "./internal/wall-finish";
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
  /**
   * 开始一次连续操作（如拖动）；到 endChange 为止的所有修改只算一步，没有实际变化时不记录。
   * 不调用时，每次修改各算一步。
   */
  beginChange(): void;
  endChange(): void;
  canUndo(): boolean;
  canRedo(): boolean;
  /** 还原最近一步修改；进行中的连续操作先结束，再作为一步还原。 */
  undo(): boolean;
  /** 恢复刚撤销的一步；撤销后又有新修改时不能再重做。 */
  redo(): boolean;
  /** 修改方案名；空白名称无效。 */
  rename(name: string): void;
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
  /** 原地更换家具款式/品类与尺寸，保留朝向 rotation 与墙饰离地高度；碰到墙时移开，房间放不下则不更换并返回 false。 */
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
  /** 清空当前家具并按当前户型结构与房间用途重新生成自动布局，可撤销。 */
  regenerateLayout(): void;
  /** 更换整间房的墙面材质，null 恢复默认。 */
  setRoomWall(id: string, materialId: string | null): void;
  /** 更换指定房间内单面墙（或连续共线墙面）的材质，null 清除单面覆盖恢复跟随整间房。 */
  setWallFace(roomId: string, faceKeys: string | readonly string[], materialId: string | null): void;
  /** 按家具目录尺码阶梯放大/缩小；无更多档位时保持不变。 */
  resize(id: string, step: 1 | -1): void;
  /** 设为指定宽深（毫米），用于目录尺码选择；靠墙的一侧不动，碰到墙时移开，房间放不下则不改并返回 false。 */
  setSize(id: string, width: number, depth: number, height?: number): boolean;
  /** 缩放至指定宽深（毫米），碰到墙时同 setSize；proportional 等比夹紧，free 按双轴独立夹紧。墙饰只改宽度，厚度固定。 */
  scaleTo(id: string, width: number, depth: number, mode?: "proportional" | "free"): boolean;
  /**
   * 拖动墙饰一端改宽度，另一端保持不动，且不超出墙面。
   * edge 为 1 表示局部 +X 端，-1 表示 -X 端；from 为拖动开始时的中心与宽度。
   */
  dragWallEdge(id: string, edge: 1 | -1, width: number, from: { x: number; y: number; width: number }): void;
  /** 改尺寸时保持不动的一侧：1 为局部正方向，-1 为负方向，0 表示两侧同时伸缩。墙饰始终为 0。 */
  fixedSides(id: string): FixedSides;
  /** 缩放时宽、深各自的下限（毫米）：通常为 200，本就更薄的家具以其原有边长为准。 */
  minSize(id: string): { width: number; depth: number };
  sizeOptions(id: string): { width: number; depth: number; height: number }[];
  seed(): PlanLayoutSeed;
  /** 仅供运营布局保存：会丢掉房间外的家具并为空房间补家具。用户方案直接保存 document。 */
  commitPreview(): { seed: PlanLayoutSeed; preview: PlanDocument };
  /** 仅供运营布局保存成功后调用，用保存结果替换画布；画布内容因此改变时清空撤销历史。 */
  acknowledge(version: number | null, preview: PlanDocument): void;
}

interface DraftOptions {
  /** 房间里最后一件落地家具被删除或移走后保持为空；默认自动补上一套。 */
  keepEmptyRooms?: boolean;
}

/** 按原样打开一份完整方案：不重新导入结构、不自动布置，也不因目录或算法版本不同丢弃家具。 */
export function openLayoutDraft(input: { document: PlanDocument } & DraftOptions): LayoutDraft {
  const document = clone(input.document);
  const furnished = Object.keys(document.furniture).length > 0;
  return new Draft({
    base: withoutFurniture(document),
    preview: document,
    disposition: furnished ? "applied" : "absent",
    version: null,
    importIssues: [],
    structureSnapshotId: document.source.structureSnapshotId,
    initialRooms: roomOverrides(document),
    // 方案的墙体可能与结构快照不同，生成种子时一并带上。
    structureModified: true,
    keepEmptyRooms: input.keepEmptyRooms,
  });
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
} & DraftOptions): LayoutDraft {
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
  const initialRooms = roomOverrides(imported.document);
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
        ...(edit.wallFaceMaterials !== undefined
          ? { wallFaceMaterials: normalizeWallFaceMap(edit.wallFaceMaterials) }
          : {}),
      };
    }
  };
  applyRoomOverrides(input.saved?.rooms);
  applyRoomOverrides(input.roomEdits);
  const base = withoutFurniture(imported.document);
  const composed = composeWithSeedDisposition(base, input.saved);
  return new Draft({
    base,
    preview: composed.document,
    disposition: composed.seedDisposition,
    version: input.version,
    importIssues: imported.issues.map((issue) => issue.message),
    structureSnapshotId: input.structureSnapshotId,
    initialRooms,
    structureModified,
    keepEmptyRooms: input.keepEmptyRooms,
  });
}

const MAX_HISTORY_STEPS = 50;
const SAME_POSITION_MM = 0.01;
const MIN_SCALE_SIDE = 200;
const MAX_SCALE_SIDE = 8000;
const MAX_ELEVATION_MM = 4000;

/** 某一刻的完整编辑状态，撤销和重做时整体换回。 */
interface DraftState {
  base: UnfurnishedPlan;
  preview: PlanDocument;
  structureDirty: boolean;
  centers: Map<string, Center>;
}

/** 变大或旋转后被墙推开前的中心；placed 与当前位置一致时才有效，缩回或转回后据此复位。 */
interface Center {
  origin: Point;
  placed: Point;
  /** 改尺寸的起始状态；连续改尺寸都由它推算，中途碰到墙也不影响缩回后的位置。 */
  base?: SizeBase;
}

type SizeBase = Footprint & Point & { sides: FixedSides };

/** size 改宽深；resize 为旋转、换款等其他原地修改。 */
type EditMode = "size" | "resize" | "move" | "pinned";

class Draft implements LayoutDraft {
  readonly importIssues: readonly string[];
  readonly structureSnapshotId: string;
  private preview: PlanDocument;
  private regionCache: { document: PlanDocument; rooms: ReturnType<typeof regions>; faces?: WallFace[]; obstacles?: MultiPolygon[]; free?: Map<string, MultiPolygon> } | null = null;
  private base: UnfurnishedPlan;
  private readonly initialRooms: Record<string, RoomOverride>;
  private versionValue: number | null;
  private disposition: SeedDisposition;
  private structureDirty: boolean;
  private readonly keepEmptyRooms: boolean;
  private undoSteps: DraftState[] = [];
  private redoSteps: DraftState[] = [];
  /** 进行中的修改开始前的状态。 */
  private pending: DraftState | null = null;
  private nextUserIdSeq = 1;
  /** 每件家具的缩放下限；只降不升，薄件放大后仍可缩回原尺寸。 */
  private readonly scaleFloors = new Map<string, { width: number; depth: number }>();
  private centers = new Map<string, Center>();

  constructor(input: {
    base: UnfurnishedPlan;
    preview: PlanDocument;
    disposition: SeedDisposition;
    version: number | null;
    importIssues: readonly string[];
    structureSnapshotId: string;
    initialRooms: Record<string, RoomOverride>;
    structureModified: boolean;
    keepEmptyRooms?: boolean;
  }) {
    this.base = input.base;
    this.preview = input.preview;
    this.disposition = input.disposition;
    this.versionValue = input.version;
    this.importIssues = input.importIssues;
    this.structureSnapshotId = input.structureSnapshotId;
    this.initialRooms = input.initialRooms;
    this.structureDirty = input.structureModified;
    this.keepEmptyRooms = input.keepEmptyRooms ?? false;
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
    this.applyStructure(result.document, new Map([[id, result.wallId]]));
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

  beginChange(): void {
    this.pending ??= this.capture();
  }

  endChange(): void {
    const before = this.pending;
    this.pending = null;
    if (!before || sameContent(before.preview, this.preview)) return;
    this.undoSteps.push(before);
    if (this.undoSteps.length > MAX_HISTORY_STEPS) this.undoSteps.shift();
    this.redoSteps = [];
  }

  canUndo(): boolean {
    return this.undoSteps.length > 0;
  }

  canRedo(): boolean {
    return this.redoSteps.length > 0;
  }

  undo(): boolean {
    this.endChange();
    return this.travel(this.undoSteps, this.redoSteps);
  }

  redo(): boolean {
    this.endChange();
    return this.travel(this.redoSteps, this.undoSteps);
  }

  rename(name: string): void {
    const trimmed = name.trim();
    if (!trimmed || trimmed === this.preview.name) return;
    this.record(() => {
      this.base.name = trimmed;
      this.preview.name = trimmed;
    });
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
    return this.insert(item);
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
      return this.insert(copy);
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
    return this.edit(id, (furniture) => {
      const wasWallMounted = isWallMounted(furniture);
      if (!isWallMounted({ categoryId })) delete furniture.elevation;
      else if (!wasWallMounted) furniture.elevation = defaultElevation(categoryId);
      furniture.categoryId = categoryId;
      furniture.presetId = presetId;
      furniture.width = width;
      furniture.depth = depth;
      furniture.height = height;
    });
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
    this.record(() => {
      delete this.preview.furniture[id];
      if (!isWallMounted(item)) this.releaseIfEmpty(roomId);
    });
  }

  renameRoom(id: string, name: string, type: string): void {
    const trimmedName = name.trim();
    const trimmedType = type.trim();
    if (!trimmedName || !trimmedType) return;
    const previewRoom = this.preview.rooms[id];
    const baseRoom = this.base.rooms[id];
    if (!previewRoom || !baseRoom) return;
    if (previewRoom.name === trimmedName && previewRoom.type === trimmedType) return;
    this.record(() => {
      this.base.rooms[id] = { ...baseRoom, name: trimmedName, type: trimmedType };
      this.preview.rooms[id] = { ...previewRoom, name: trimmedName, type: trimmedType };
      this.regionCache = null;
    });
  }

  regenerateLayout(): void {
    this.record(() => {
      const clean = withoutFurniture(this.preview);
      this.base = clean;
      this.preview = defaultLayout(clone(clean)).document;
      this.regionCache = null;
      this.centers.clear();
      this.scaleFloors.clear();
    });
  }

  setRoomWall(id: string, materialId: string | null): void {
    const room = this.preview.rooms[id];
    if (!room || (room.wallMaterialId ?? null) === materialId) return;
    if (materialId !== null && !wallMaterials.some((material) => material.id === materialId)) return;
    this.record(() => {
      this.applyRoomWall(id, materialId);
      this.regionCache = null;
    });
  }

  setWallFace(roomId: string, faceKeys: string | readonly string[], materialId: string | null): void {
    const room = this.preview.rooms[roomId];
    if (!room) return;
    if (materialId !== null && !wallMaterials.some((material) => material.id === materialId)) return;
    const keys = (typeof faceKeys === "string" ? [faceKeys] : faceKeys)
      .filter((key, index, list) => list.indexOf(key) === index)
      .filter((key) => {
        const parsed = parseWallFaceKey(key);
        return parsed !== null && Boolean(this.preview.walls[parsed.wallId]);
      });
    if (keys.length === 0) return;
    const current = room.wallFaceMaterials ?? {};
    const changed = keys.some((key) => (current[key] ?? null) !== materialId);
    if (!changed) return;
    this.record(() => {
      this.applyWallFace(roomId, keys, materialId);
      this.regionCache = null;
    });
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
    }, "size");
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
    }, "size");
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
        next.wallMaterialId !== initial.wallMaterialId ||
        !sameContent(next.wallFaceMaterials ?? null, initial.wallFaceMaterials ?? null)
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
    if (!sameContent(this.preview, preview)) {
      this.undoSteps = [];
      this.redoSteps = [];
      this.pending = null;
    }
    this.preview = clone(preview);
    this.disposition = Object.keys(this.preview.furniture).length > 0 ? "applied" : "absent";
  }

  /**
   * 修改后墙饰重新贴墙，落地家具避开墙；房间放不下时还原并返回 false。
   * move 按新位置找墙或房间；pinned 仅用于墙饰，保持在原墙面并采用给定位置；resize 另按原中心复位；
   * size 同 resize，但落地家具靠墙的一侧不动。
   */
  private edit(id: string, apply: (item: Furniture) => void, mode: EditMode = "resize"): boolean {
    return this.record(() => this.applyEdit(id, apply, mode));
  }

  private applyEdit(id: string, apply: (item: Furniture) => void, mode: EditMode): boolean {
    const item = this.preview.furniture[id];
    if (!item) return true;
    const before = this.roomAt(item);
    const previous = clone(item);
    const wallMounted = isWallMounted(item);
    const face = wallMounted && mode !== "move" ? mountedFace(this.faces(), item) : null;
    const base = mode === "size" && !wallMounted ? this.sizeBase(id, item) : undefined;
    apply(item);
    item.origin = "user";
    const known = this.centers.get(id);
    const restorable = (mode === "resize" || mode === "size") && wallMounted === isWallMounted(item) && (!wallMounted || face !== null);
    const origin = base
      ? resizedCenter(base, item)
      : restorable && known?.placed.x === item.x && known.placed.y === item.y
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
    } else if (base) {
      Object.assign(item, origin);
    }
    this.centers.set(id, { origin: mode === "move" && !isWallMounted(item) ? { x: item.x, y: item.y } : origin, placed: { x: item.x, y: item.y }, base });
    if (!wallMounted) this.releaseIfEmpty(before);
    return true;
  }

  fixedSides(id: string): FixedSides {
    const item = this.preview.furniture[id];
    return item && !isWallMounted(item) ? this.sizeBase(id, item).sides : { x: 0, y: 0 };
  }

  private sizeBase(id: string, item: Furniture): SizeBase {
    const known = this.centers.get(id);
    const valid = known?.placed.x === item.x && known.placed.y === item.y;
    if (valid && known.base?.rotation === item.rotation) return known.base;
    const { width, depth, rotation } = item;
    const sides = wallSides(this.obstacles(), item);
    // 旋转、换款时被墙推开过的方向仍以原位置为准，缩回或转回后才能复位；房间外不避墙，按当前位置算。
    const origin = valid && this.roomAt(item) ? known.origin : item;
    const pushed = toLocal(sub(item, origin), rotation);
    return {
      x: origin.x, y: origin.y, width, depth, rotation,
      sides: {
        x: Math.abs(pushed.x) > SAME_POSITION_MM ? 0 : sides.x,
        y: Math.abs(pushed.y) > SAME_POSITION_MM ? 0 : sides.y,
      },
    };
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
    const obstacles = this.obstacles();
    cache.free ??= new Map();
    const key = `${roomId}:${size.width}:${size.depth}:${size.rotation}`;
    let free = cache.free.get(key);
    if (!free) {
      free = freeCenters(room, obstacles, size);
      if (cache.free.size >= MAX_FREE_CACHE) cache.free.clear();
      cache.free.set(key, free);
    }
    return free;
  }

  /** 贴到指定墙面，未指定时取附近最近的墙面；附近没有墙则保持原位。 */
  private mount(item: Furniture, face: WallFace | null): void {
    const target = face ?? nearestWallFace(this.faces(), item, item.depth, this.roomAt(item));
    if (target) Object.assign(item, mountOnFace(target, item));
  }

  /** 某间房间地面家具被清空时，用其余种子 + 自动布局把该间补回，避免留下空房；墙饰不算，且原样保留。 */
  private releaseIfEmpty(roomId: string | null): void {
    if (this.keepEmptyRooms || !roomId || this.furnitureIn(roomId).some(([, item]) => !isWallMounted(item))) return;
    this.fillEmptyRooms();
  }

  /** 与保存时的补齐一致，但房间外的家具原样保留，由页面提示处理。 */
  private fillEmptyRooms(): void {
    const seed = this.seed();
    const composed = composeWithSeedDisposition(this.base, Object.keys(seed.furniture).length > 0 ? seed : null);
    const furniture = Object.fromEntries(Object.entries(this.preview.furniture).filter(([, item]) => !this.roomAt(item)));
    for (const [id, item] of Object.entries(composed.document.furniture)) {
      // 补入的家具可能沿用房间外那件的编号，需另取。
      let key = id;
      while (key in furniture) key += "-new";
      furniture[key] = item;
    }
    this.preview = { ...composed.document, furniture };
    this.disposition = composed.seedDisposition;
  }

  private furnitureIn(roomId: string): [string, Furniture][] {
    return Object.entries(this.preview.furniture).filter(([, item]) => this.roomAt(item) === roomId);
  }

  private insert(item: Furniture): string {
    const id = this.allocateUserId(item.categoryId);
    this.record(() => {
      this.preview.furniture[id] = item;
    });
    return id;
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

  private applyWallFace(roomId: string, faceKeys: readonly string[], materialId: string | null): void {
    for (const document of [this.base, this.preview]) {
      const room = document.rooms[roomId];
      if (!room) continue;
      const next = { ...room };
      const map: Record<string, string | null> = { ...(room.wallFaceMaterials ?? {}) };
      for (const key of faceKeys) {
        if (materialId === null) delete map[key];
        else map[key] = materialId;
      }
      if (Object.keys(map).length > 0) next.wallFaceMaterials = map;
      else delete next.wallFaceMaterials;
      document.rooms[roomId] = next;
    }
  }

  /** 执行一次修改并记为一步；已在连续操作中时并入那一步。 */
  private record<T>(change: () => T): T {
    if (this.pending) return change();
    this.beginChange();
    try {
      return change();
    } finally {
      this.endChange();
    }
  }

  private capture(): DraftState {
    return {
      base: clone(this.base),
      preview: clone(this.preview),
      structureDirty: this.structureDirty,
      centers: new Map(this.centers),
    };
  }

  private travel(from: DraftState[], to: DraftState[]): boolean {
    const state = from.pop();
    if (!state) return false;
    to.push(this.capture());
    this.base = state.base;
    this.preview = state.preview;
    this.structureDirty = state.structureDirty;
    this.centers = state.centers;
    this.regionCache = null;
    return true;
  }

  private applyStructure(nextDocument: PlanDocument, movedWallIds?: ReadonlyMap<string, string>): void {
    this.record(() => {
      const nextPreview = clone(nextDocument);
      remapWallFaceMaterials(this.preview, nextPreview, movedWallIds);
      nextPreview.furniture = clone(this.preview.furniture);
      this.base = withoutFurniture(nextPreview);
      this.preview = nextPreview;
      this.structureDirty = true;
      this.regionCache = null;
      // 墙变了，靠墙的一侧须重新判断。
      for (const [id, { origin, placed }] of this.centers) this.centers.set(id, { origin, placed });
    });
  }

  private rooms(): ReturnType<typeof regions> {
    if (this.regionCache?.document !== this.preview) {
      this.regionCache = { document: this.preview, rooms: regions(this.preview) };
    }
    return this.regionCache.rooms;
  }

  private obstacles(): MultiPolygon[] {
    this.rooms();
    return this.regionCache!.obstacles ??= floorObstacles(this.preview);
  }

  private faces(): WallFace[] {
    const rooms = this.rooms();
    const cache = this.regionCache!;
    cache.faces ??= wallFaces(this.preview, rooms);
    return cache.faces;
  }
}

/** 内容是否相同；忽略浮点误差和家具的 origin 标记，空值与缺省视为相同。 */
function sameContent(a: unknown, b: unknown): boolean {
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) <= SAME_POSITION_MM;
  if (typeof a !== "object" || typeof b !== "object" || !a || !b) return (a ?? null) === (b ?? null);
  const left = a as Record<string, unknown>;
  const right = b as Record<string, unknown>;
  return [...new Set([...Object.keys(left), ...Object.keys(right)])].every(
    (key) => (key === "origin" && typeof left[key] === "string") || sameContent(left[key], right[key]),
  );
}

function roomOverrides(document: PlanDocument): Record<string, RoomOverride> {
  return Object.fromEntries(Object.entries(document.rooms).map(([id, room]) => [id, roomOverride(room)]));
}

/** 可单独保存的房间属性；未设置墙面时不带该字段。 */
function roomOverride(room: PlanDocument["rooms"][string]): RoomOverride {
  const wallFaceMaterials = normalizeWallFaceMap(room.wallFaceMaterials);
  return {
    name: room.name,
    type: room.type,
    ...(room.wallMaterialId ? { wallMaterialId: room.wallMaterialId } : {}),
    ...(wallFaceMaterials ? { wallFaceMaterials } : {}),
  };
}

function normalizeWallFaceMap(
  source?: Record<string, string | null> | null,
): Record<string, string | null> | undefined {
  if (!source) return undefined;
  const entries = Object.entries(source).filter(([, value]) => typeof value === "string" && value.length > 0);
  if (entries.length === 0) return undefined;
  return Object.fromEntries(entries);
}

function normalizeElevation(elevation: number | undefined, categoryId: string): number {
  return elevation !== undefined && Number.isFinite(elevation)
    ? Math.round(Math.max(0, Math.min(MAX_ELEVATION_MM, elevation)))
    : defaultElevation(categoryId);
}
