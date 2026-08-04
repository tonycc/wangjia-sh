import type {
  FloorPlanSearchResult,
  SelectedRoomNameOverride,
  StructureLayout,
  StructureSnapshot,
  StyleTemplate,
} from "../../services/api";
import {
  getErrorMessage,
  getSelectedPlan,
  getSelectedRoomNameOverrides,
  getSelectedStructureSnapshot,
  getSelectedStyleTemplate,
  getStructureLayout,
  getStructureSnapshot,
  saveLayoutOverride,
} from "../../services/api";
import { ApiError } from "../../services/api";
import type { ConfirmStructure, PlanFurniture } from "../../lib/floorplan/plan-view";
import {
  getSnapshotStageScale,
  isAcRoomName,
  toConfirmStructure,
  toFurnitureOverlay,
} from "../../lib/floorplan/plan-view";
import type { EditableFurniture } from "../../lib/floorplan/furniture-edit";
import {
  toEditable,
  toOverrideItem,
  validateFurniture,
} from "../../lib/floorplan/furniture-edit";
import {
  applyFurnitureAssetMap,
  applyRoomMaterialProfile,
  preloadFurnitureAssetMap,
  toLayoutDecorStyle,
} from "../../lib/floorplan/layout-preview";
import type { ThreeFurnitureItem, ThreeSceneData } from "../../lib/floorplan/three-scene";
import { toThreeFurnitureItems, toThreeSceneData } from "../../lib/floorplan/three-scene";

type LayoutPresentation = "structure" | "draft" | "final";

function loadFurniturePreviewAsset(source: string): Promise<string | null> {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (path: string | null) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timeoutId);
      resolve(path);
    };
    // 单个COS资源异常不能让页面永久停留在草稿态；超时后统一使用本地SVG。
    const timeoutId = setTimeout(() => finish(null), 5000);
    wx.getImageInfo({
      src: source,
      success: (result) => finish(result.path || source),
      fail: () => finish(null),
    });
  });
}

// 编辑态:按房间持有可变家具(x/y 为相对 origin_world 的局部坐标)
type EditRoomState = {
  items: EditableFurniture[];
  label: string;
  originX: number;
  originY: number;
  polygonLocal: Point2D[];
  roomId: string;
};

type LayoutRoom = {
  areaText: string;
  id: string;
  name: string;
  typeClass: string;
};

type LayoutPreview = {
  rooms: LayoutRoom[];
};

type Point2D = {
  x: number;
  y: number;
};

type GeometryBounds = {
  maxX: number;
  maxY: number;
  minX: number;
  minY: number;
};

type RoomGeometry = {
  areaText: string;
  bounds: GeometryBounds;
  id: string;
  name: string;
  points: Point2D[];
  sortOrder: number;
  typeClass: string;
};

const ARC_SEGMENT_COUNT = 18;

function getString(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function getNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }

  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  return null;
}

function getRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null ? value as Record<string, unknown> : null;
}

function getArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function getRecordList(value: unknown): Record<string, unknown>[] {
  return getArray(value)
    .map((item) => getRecord(item))
    .filter((item): item is Record<string, unknown> => item !== null);
}

function toPoint(value: unknown): Point2D | null {
  const point = getRecord(value);

  if (!point) {
    return null;
  }

  const x = getNumber(point.x);
  const y = getNumber(point.y);
  return x === null || y === null ? null : { x, y };
}

function toClassSuffix(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-zA-Z0-9-]/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-|-$/g, "");
}

function formatAreaText(area: number | null): string {
  return area === null ? "" : `${area.toFixed(2)}㎡`;
}

function pointsEqual(left: Point2D, right: Point2D): boolean {
  return Math.abs(left.x - right.x) < 0.001 && Math.abs(left.y - right.y) < 0.001;
}

function pushPoint(points: Point2D[], point: Point2D): void {
  const lastPoint = points[points.length - 1];

  if (!lastPoint || !pointsEqual(lastPoint, point)) {
    points.push(point);
  }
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

function toCurvePoints(curveValue: unknown): Point2D[] {
  const curve = getRecord(curveValue);

  if (!curve) {
    return [];
  }

  if (getString(curve.tp) === "ARC2") {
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

function toRoomPoints(room: Record<string, unknown>): Point2D[] {
  return toCurveLoopPoints(room.roomContour);
}

function buildGeometryBounds(pointGroups: Point2D[][]): GeometryBounds | null {
  const points = pointGroups.flat();

  if (points.length === 0) {
    return null;
  }

  return {
    maxX: Math.max(...points.map((point) => point.x)),
    maxY: Math.max(...points.map((point) => point.y)),
    minX: Math.min(...points.map((point) => point.x)),
    minY: Math.min(...points.map((point) => point.y)),
  };
}

function toBounds(points: Point2D[]): GeometryBounds | null {
  return buildGeometryBounds([points]);
}

function toRoomNameOverrideMap(overrides: SelectedRoomNameOverride[]): Map<string, string> {
  return new Map(
    overrides
      .map((override) => [override.room_id, getString(override.name)] as const)
      .filter(([, name]) => Boolean(name)),
  );
}

function toLayoutRooms(
  sourceRooms: Record<string, unknown>[],
  roomNameOverrides: SelectedRoomNameOverride[] = [],
): RoomGeometry[] {
  const overrideNames = toRoomNameOverrideMap(roomNameOverrides);

  return sourceRooms
    // 空调机位不是可查看空间(与户型图渲染同口径)
    .filter((room) => !isAcRoomName(getString(room.name) || getString(room.roomName)))
    .map((room, index): RoomGeometry | null => {
      const points = toRoomPoints(room);
      const bounds = toBounds(points);

      if (!bounds) {
        return null;
      }

      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      const roomType = getString(room.roomType) || getString(room.room_type) || "";
      const roomName = overrideNames.get(id) || getString(room.name) ||
        getString(room.roomName) || "未命名空间";
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        bounds,
        id,
        name: roomName,
        points,
        sortOrder: getNumber(room.displayOrder) ?? getNumber(room.display_order) ?? index,
        typeClass: `room-type-${toClassSuffix(roomType) || "unknown"}`,
      };
    })
    .filter((room): room is RoomGeometry => room !== null)
    .sort((left, right) => left.sortOrder - right.sortOrder);
}

function toLayoutPreview(
  structureSnapshot: StructureSnapshot,
  roomNameOverrides: SelectedRoomNameOverride[] = [],
): LayoutPreview {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  return {
    rooms: toLayoutRooms(sourceRooms, roomNameOverrides).map((room) => ({
      areaText: room.areaText,
      id: room.id,
      name: room.name,
      typeClass: room.typeClass,
    })),
  };
}

Page({
  data: {
    creating: false,
    createJobIdempotencyKey: "",
    errorMessage: "",
    loading: false,
    plan: null as FloorPlanSearchResult | null,
    rooms: [] as LayoutRoom[],
    style: null as StyleTemplate | null,
    previewStructure: null as ConfirmStructure | null,
    previewFurniture: [] as PlanFurniture[],
    previewScale: 1,
    layoutPresentation: "structure" as LayoutPresentation,
    layoutNotice: "",
    layoutDecorStyle: "modern-minimal" as ReturnType<typeof toLayoutDecorStyle>,
    // 鸟瞰 3D:整屋娃娃屋(木地板+真实家具模型),与 2D 布局图切换。浏览态,家具编辑仍在 2D
    viewMode: "2d" as "2d" | "3d",
    threeSceneData: null as ThreeSceneData | null,
    threeFurniture: [] as ThreeFurnitureItem[],
    threeScale: 1,
    focusRoomId: "",
    previewLoading: false,
    previewError: "",
    spacePanelVisible: false,
    structureSnapshotId: "",
  },

  // 结构快照原始数据(实例属性,不进 data):家具叠加层与结构层共用同一映射
  structureSnapshot: null as StructureSnapshot | null,
  // 布局数据与常驻编辑态(实例属性):家具默认可拖,松手自动保存
  layoutData: null as StructureLayout | null,
  layoutRevision: 0,
  stageScale: 0,
  editRoomsState: [] as EditRoomState[],
  layoutDirty: false,
  savingLayout: false,
  pendingSave: false,
  layoutPresentationToken: 0,
  resolvedFurnitureAssets: new Map<string, string>(),

  onLoad() {
    const plan = getSelectedPlan();
    const style = getSelectedStyleTemplate();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    if (!style) {
      this.setData({ errorMessage: "请先选择装修风格" });
      return;
    }

    this.setData({
      errorMessage: "",
      layoutDecorStyle: toLayoutDecorStyle(style.code),
      plan,
      style,
    });
    void this.loadLayout(plan);
    // 双轨开关:进页时异步刷新缓存,跳转效果图页时按缓存选 3D/2D 链路
  },

  onUnload() {
    // 使离页后完成的贴图预加载失效，避免异步回写已销毁页面。
    this.layoutPresentationToken += 1;
  },

  onShow() {
    const plan = this.data.plan;
    if (!plan) {
      return;
    }
    // 几何布局与风格无关(求解器不吃风格),换风格仅重新绑定彩平材质,不重新求解。
    const style = getSelectedStyleTemplate();
    if (style && style.id !== this.data.style?.id) {
      this.setData({
        layoutDecorStyle: toLayoutDecorStyle(style.code),
        style,
      });
      this.setData({ previewStructure: this.buildStructureView() });
    }
  },

  async loadLayout(plan: FloorPlanSearchResult) {
    this.layoutPresentationToken += 1;
    this.resolvedFurnitureAssets.clear();
    this.setData({
      errorMessage: "",
      layoutPresentation: "structure",
      layoutNotice: "",
      loading: true,
      previewFurniture: [],
      rooms: [],
    });

    try {
      const selectedSnapshot = getSelectedStructureSnapshot(plan.plan_id);
      if (!selectedSnapshot) {
        throw new Error("当前流程缺少已确认的户型结构，请返回确认户型");
      }
      const structureSnapshot = await getStructureSnapshot(
        selectedSnapshot.structure_snapshot_id,
      );
      const overrides = getSelectedRoomNameOverrides();
      const preview = toLayoutPreview(structureSnapshot, overrides);

      if (preview.rooms.length === 0) {
        this.setData({
          errorMessage: "后端未返回可生成布局的空间数据",
          loading: false,
        });
        return;
      }

      // 结构层与户型确认页同一渲染(墙/门窗/飘窗符号),空间名应用用户命名
      this.structureSnapshot = structureSnapshot;
      this.setData({
        loading: false,
        previewStructure: this.buildStructureView(),
        // 鸟瞰 3D 结构数据(整屋墙体/门窗,与户型确认页 3D 同源);家具随布局到位再补
        threeSceneData: this.buildThreeSceneData(),
        rooms: preview.rooms,
        structureSnapshotId: structureSnapshot.id,
      });

      void this.loadGeometricPreview(structureSnapshot.id);
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型布局加载失败"),
        loading: false,
      });
    }
  },

  // 结构层视图:应用用户空间命名 + 当前聚焦空间
  buildStructureView(): ConfirmStructure | null {
    if (!this.structureSnapshot) {
      return null;
    }

    const structure = toConfirmStructure(this.structureSnapshot, this.data.focusRoomId);
    const nameById = new Map(
      getSelectedRoomNameOverrides().map((item) => [item.room_id, item.name]),
    );
    structure.rooms = structure.rooms.map((room) => {
      const name = nameById.get(room.id);
      return name ? { ...room, name } : room;
    });
    structure.rooms = applyRoomMaterialProfile(structure.rooms, this.data.layoutDecorStyle);
    return structure;
  },

  // 家具层视图:当前布局(或编辑态)按聚焦空间渲染
  buildFurnitureView(): PlanFurniture[] {
    if (!this.structureSnapshot || !this.layoutData) {
      return [];
    }
    return applyFurnitureAssetMap(
      toFurnitureOverlay(
        this.structureSnapshot,
        this.layoutData,
        undefined,
        this.data.focusRoomId,
      ),
      this.resolvedFurnitureAssets,
    );
  },

  // 鸟瞰 3D 场景:聚焦单空间时只渲染该空间(与 2D 聚焦同口径),空 id = 全屋
  buildThreeSceneData(): ThreeSceneData | null {
    if (!this.structureSnapshot) {
      return null;
    }
    return toThreeSceneData(this.structureSnapshot, this.data.focusRoomId || undefined);
  },

  // 构建常驻编辑态:布局加载即可自由拖动家具(无显式编辑模式)
  buildEditState(layout: StructureLayout) {
    this.editRoomsState = layout.rooms
      .filter((room) => !isAcRoomName(room.room_label))
      .map((room) => ({
        items: room.items.map(toEditable),
        label: room.room_label,
        originX: room.origin_world_x,
        originY: room.origin_world_y,
        polygonLocal: (room.polygon ?? []).map((p) => ({ x: p[0], y: p[1] })),
        roomId: room.room_id,
      }));
    this.layoutDirty = false;
  },

  // 编辑态 → 临时布局 → 家具叠加层(出界红框)
  refreshEditOverlay() {
    if (!this.structureSnapshot || !this.layoutData) {
      return;
    }

    const invalidIds: string[] = [];
    const rooms = this.editRoomsState.map((room) => {
      for (const violation of validateFurniture(room.items, room.polygonLocal)) {
        invalidIds.push(`${room.roomId}-${violation.slotId}`);
      }
      return {
        items: room.items.map(toOverrideItem),
        origin_world_x: room.originX,
        origin_world_y: room.originY,
        polygon: room.polygonLocal.map((p) => [p.x, p.y]),
        room_id: room.roomId,
        room_label: room.label,
        skipped: [],
      };
    });
    const draftLayout = { ...this.layoutData, rooms } as StructureLayout;
    this.setData({
      previewFurniture: applyFurnitureAssetMap(
        toFurnitureOverlay(
          this.structureSnapshot,
          draftLayout,
          invalidIds,
          this.data.focusRoomId,
        ),
        this.resolvedFurnitureAssets,
      ),
    });
  },

  // 组件家具拖拽回调:舞台位移 → 世界毫米(等比缩放,屏幕 y 与世界 y 相反);
  // 松手自动贴墙并静默保存,失败才提示
  handleFurnitureDrag(event: {
    detail: { id: string; phase: "move" | "end"; stageDx: number; stageDy: number };
  }) {
    if (!this.stageScale || this.editRoomsState.length === 0) {
      return;
    }

    const { id, phase, stageDx, stageDy } = event.detail;
    const room = this.editRoomsState.find((candidate) =>
      id.startsWith(`${candidate.roomId}-`),
    );

    if (!room) {
      return;
    }

    const slotId = id.slice(room.roomId.length + 1);
    const item = room.items.find((candidate) => candidate.slotId === slotId);

    if (!item) {
      return;
    }

    if (phase === "move") {
      item.xMm += stageDx / this.stageScale;
      item.yMm -= stageDy / this.stageScale;
      this.layoutDirty = true;
      this.refreshEditOverlay();
    } else {
      // 拖拽只平移,保持家具原朝向(不做贴墙自动转向)
      this.refreshEditOverlay();
      void this.autoSaveLayout();
    }
  },

  // 自动保存:防重入,保存期间的新改动排队补存一次;
  // 422(家具出房间)提示后保留本地摆位待用户继续调整;409 拉最新布局刷新
  async autoSaveLayout(): Promise<boolean> {
    const snapshotId = this.data.structureSnapshotId;

    if (!snapshotId || !this.layoutDirty) {
      return !this.layoutDirty;
    }
    if (this.savingLayout) {
      this.pendingSave = true;
      return false;
    }

    this.savingLayout = true;
    this.layoutDirty = false;
    try {
      const updated = await saveLayoutOverride(snapshotId, {
        expected_revision: this.layoutRevision,
        rooms: this.editRoomsState.map((room) => ({
          items: room.items.map(toOverrideItem),
          room_id: room.roomId,
        })),
      });
      this.layoutData = updated;
      this.layoutRevision = updated.layout_revision;
      // 保存后的布局同步给鸟瞰 3D,切到 3D 时家具位置与 2D 一致(聚焦时只取该空间)
      this.setData({
        threeFurniture: toThreeFurnitureItems(updated, this.data.focusRoomId || undefined),
      });
      return true;
    } catch (error) {
      this.layoutDirty = true;
      if (error instanceof ApiError && error.statusCode === 409) {
        // 版本冲突(其它端已保存新布局):拉取最新覆盖本地,避免反复冲突
        wx.showToast({ icon: "none", title: "布局已在其它设备更新,已同步最新" });
        void this.loadGeometricPreview(snapshotId);
        return false;
      }
      if (error instanceof ApiError && error.statusCode === 422) {
        wx.showToast({
          icon: "none",
          title: "家具需摆放在房间内,请调整红框家具",
          duration: 2200,
        });
        return false;
      }
      wx.showToast({
        icon: "none",
        title: getErrorMessage(error, "布局保存失败,请稍后重试"),
      });
      return false;
    } finally {
      this.savingLayout = false;
      if (this.pendingSave) {
        this.pendingSave = false;
        void this.autoSaveLayout();
      }
    }
  },

  // 家具布局层(含用户拖拽覆盖),与结构层共用同一坐标映射叠加渲染
  async loadGeometricPreview(snapshotId: string) {
    const presentationToken = ++this.layoutPresentationToken;
    this.resolvedFurnitureAssets.clear();
    this.setData({
      layoutPresentation: "structure",
      previewLoading: true,
      previewError: "",
      previewFurniture: [],
    });
    try {
      const layout = await getStructureLayout(snapshotId);
      if (presentationToken !== this.layoutPresentationToken) {
        return;
      }
      this.layoutData = layout;
      this.layoutRevision = layout.layout_revision;
      this.stageScale = this.structureSnapshot
        ? getSnapshotStageScale(this.structureSnapshot, this.data.focusRoomId) ?? 0
        : 0;
      this.buildEditState(layout);
      const draftFurniture = this.buildFurnitureView();
      // 第一阶段:结构与本地 SVG 家具立即可见；setData 回调确保至少先完成一次草稿绘制。
      await new Promise<void>((resolve) => {
        this.setData({
          layoutPresentation: "draft",
          layoutNotice: layout.override_stale
            ? "户型结构已调整，原家具摆位已失效，已按新户型重新生成布局"
            : "",
          previewFurniture: draftFurniture,
          // 鸟瞰 3D 家具(含用户覆盖);与 render-space 同源 toThreeFurnitureItems,聚焦时只取该空间
          threeFurniture: toThreeFurnitureItems(layout, this.data.focusRoomId || undefined),
          previewLoading: false,
        }, resolve);
      });

      // 第二阶段:并行预加载照片级俯视贴图；失败项提前回退本地 SVG，再原位切换彩平态。
      const resolvedAssets = await preloadFurnitureAssetMap(
        draftFurniture,
        loadFurniturePreviewAsset,
      );
      if (presentationToken !== this.layoutPresentationToken) {
        return;
      }
      this.resolvedFurnitureAssets = resolvedAssets;
      this.setData({
        layoutPresentation: "final",
        previewFurniture: this.buildFurnitureView(),
      });
    } catch (error) {
      if (presentationToken !== this.layoutPresentationToken) {
        return;
      }
      this.setData({
        previewError: getErrorMessage(error, "户型布局图加载失败"),
        previewLoading: false,
      });
    }
  },

  handlePreviewScaleChange(event: { detail: { scale: number } }) {
    this.setData({ previewScale: event.detail.scale });
  },

  // 2D 布局图 / 鸟瞰 3D 切换。3D 为整屋浏览(拖拽旋转 + 捏合缩放),家具编辑仍在 2D
  handleSwitchLayoutMode(event: WechatMiniprogram.TouchEvent) {
    const mode = String(event.currentTarget.dataset.mode ?? "2d") === "3d" ? "3d" : "2d";
    if (mode !== this.data.viewMode) {
      this.setData({ viewMode: mode });
    }
  },

  handleThreeScaleChange(event: { detail: { scale: number } }) {
    this.setData({ threeScale: event.detail.scale });
  },

  handleSwitchStyle() {
    wx.navigateBack({ delta: 1 });
  },

  handleToggleSpacePanel() {
    this.setData({ spacePanelVisible: !this.data.spacePanelVisible });
  },

  // 按空间查看:聚焦单空间(只显示该空间的结构与家具并放大),空 id = 回到全屋。
  // 面板保持展开便于连续切换对比,由右上角关闭按钮手动收起
  handleSelectSpace(event: WechatMiniprogram.TouchEvent) {
    const roomId = String(event.currentTarget.dataset.roomId ?? "");

    if (roomId === this.data.focusRoomId) {
      return;
    }

    this.setData({ focusRoomId: roomId, previewScale: 1, threeScale: 1 });
    this.stageScale = this.structureSnapshot
      ? getSnapshotStageScale(this.structureSnapshot, roomId) ?? 0
      : 0;
    this.setData({
      previewStructure: this.buildStructureView(),
      previewFurniture: this.buildFurnitureView(),
      // 鸟瞰同步:聚焦单空间只渲染该空间(与 2D 同口径),空 id 回全屋
      threeSceneData: this.buildThreeSceneData(),
      threeFurniture: this.layoutData
        ? toThreeFurnitureItems(this.layoutData, roomId || undefined)
        : [],
    });
  },

  async handleCreateRenderJob() {
    const plan = this.data.plan;
    const style = this.data.style;
    const snapshotId = this.data.structureSnapshotId;

    if (
      this.data.loading ||
      this.data.previewLoading ||
      this.data.layoutPresentation !== "final" ||
      this.data.rooms.length === 0
    ) {
      return;
    }

    if (!plan || !style || !snapshotId) {
      this.setData({ errorMessage: "请先选择户型和风格" });
      return;
    }

    // 渲染前兜底:布局有未保存改动(自动保存失败残留)先保存,失败阻断
    if (this.layoutDirty && !(await this.autoSaveLayout())) {
      return;
    }

    // 逐空间渲染:进入效果页(plan/style 已存于 storage),用户在页内选空间逐个渲染;
    // 双轨并存:按运营端开关选择 2D 平面版/3D 预览版页面
    wx.navigateTo({
      url: `/pages/render-space/index?snapshotId=${encodeURIComponent(snapshotId)}`,
    });
  },
});
