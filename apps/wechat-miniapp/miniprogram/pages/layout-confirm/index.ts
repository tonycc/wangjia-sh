import type {
  FloorPlanSearchResult,
  SelectedRoomNameOverride,
  StructureSnapshot,
  StyleTemplate,
} from "../../services/api";
import {
  createFloorplanSnapshot,
  createIdempotencyKey,
  createRenderJob,
  generateColoredPreview,
  getErrorMessage,
  getSelectedPlan,
  getSelectedRoomNameOverrides,
  getSelectedStyleTemplate,
  saveLatestRenderJob,
} from "../../services/api";
import { guardProtectedPage } from "../../services/session";
import { requestRenderDoneSubscription } from "../../services/subscribe-message";

type ColoredOverlayRoom = {
  id: string;
  name: string;
  areaText: string;
  leftPct: number;
  topPct: number;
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

function getStyleName(style: StyleTemplate | null): string {
  return style?.name ?? "已选风格";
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
    styleName: "已选风格",
    coloredImageUrl: "",
    coloredOverlayRooms: [] as ColoredOverlayRoom[],
    coloredCompass: null as { leftPct: number; topPct: number } | null,
    coloredLoading: false,
    coloredError: "",
    productCategories: [] as Array<{
      id: string;
      name: string;
      products: Array<{ iconClass: string; id: string; name: string }>;
    }>,
    productPanelVisible: false,
    selectedProductId: "",
    spacePanelVisible: false,
  },

  onLoad() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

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
      plan,
      style,
      styleName: getStyleName(style),
    });
    void this.loadLayout(plan);
  },

  onShow() {
    const plan = this.data.plan;
    if (!plan) {
      return;
    }
    const style = getSelectedStyleTemplate();
    if (style && style.id !== this.data.style?.id) {
      this.setData({ style, styleName: getStyleName(style) });
      void this.loadColoredPreview(plan, style);
    }
  },

  async onPullDownRefresh() {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      wx.stopPullDownRefresh();
      return;
    }

    const plan = this.data.plan ?? getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      wx.stopPullDownRefresh();
      return;
    }

    try {
      await this.loadLayout(plan);
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadLayout(plan: FloorPlanSearchResult) {
    this.setData({
      errorMessage: "",
      loading: true,
      rooms: [],
    });

    try {
      const snapshots = await createFloorplanSnapshot(plan.plan_id);
      const preview = toLayoutPreview(snapshots.structure_snapshot, getSelectedRoomNameOverrides());

      if (preview.rooms.length === 0) {
        this.setData({
          errorMessage: "后端未返回可生成布局的空间数据",
          loading: false,
        });
        return;
      }

      this.setData({
        loading: false,
        rooms: preview.rooms,
      });

      const style = this.data.style;
      if (style) {
        void this.loadColoredPreview(plan, style);
      }
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型布局加载失败"),
        loading: false,
      });
    }
  },

  async loadColoredPreview(plan: FloorPlanSearchResult, style: StyleTemplate) {
    this.setData({ coloredLoading: true, coloredError: "", coloredImageUrl: "" });
    try {
      const preview = await generateColoredPreview(
        plan.plan_id,
        style.id,
        getSelectedRoomNameOverrides(),
      );
      const width = preview.canvas.width || 1;
      const height = preview.canvas.height || 1;
      const rooms: ColoredOverlayRoom[] = preview.overlay.rooms.map((room) => ({
        id: room.id,
        name: room.name,
        areaText: room.area_text,
        leftPct: (room.cx / width) * 100,
        topPct: (room.cy / height) * 100,
      }));
      this.setData({
        coloredImageUrl: preview.image_url,
        coloredOverlayRooms: rooms,
        coloredCompass: {
          leftPct: (preview.overlay.compass.cx / width) * 100,
          topPct: (preview.overlay.compass.cy / height) * 100,
        },
        coloredLoading: false,
      });
    } catch (error) {
      this.setData({
        coloredError: getErrorMessage(error, "彩平图生成失败"),
        coloredLoading: false,
      });
    }
  },

  handleSwitchStyle() {
    wx.navigateBack({ delta: 1 });
  },

  handleToggleSpacePanel() {
    this.setData({ spacePanelVisible: !this.data.spacePanelVisible });
  },

  handleSelectSpace(event: WechatMiniprogram.TouchEvent) {
    const roomId = String(event.currentTarget.dataset.roomId ?? "");
    if (roomId) {
      wx.showToast({ title: `已选择空间`, icon: "none", duration: 1200 });
    }
    this.setData({ spacePanelVisible: false });
  },

  handleToggleProductPanel() {
    if (this.data.productCategories.length === 0) {
      this.setData({
        productCategories: [
          {
            id: "floor",
            name: "地面材料",
            products: [
              { iconClass: "icon-floor-wood", id: "floor-wood", name: "实木地板" },
              { iconClass: "icon-floor-tile", id: "floor-tile", name: "瓷砖" },
              { iconClass: "icon-floor-stone", id: "floor-stone", name: "大理石" },
              { iconClass: "icon-floor-laminate", id: "floor-laminate", name: "复合地板" },
            ],
          },
          {
            id: "wall",
            name: "墙面材料",
            products: [
              { iconClass: "icon-wall-paint", id: "wall-paint", name: "乳胶漆" },
              { iconClass: "icon-wall-paper", id: "wall-paper", name: "壁纸" },
              { iconClass: "icon-wall-panel", id: "wall-panel", name: "护墙板" },
              { iconClass: "icon-wall-tile", id: "wall-tile", name: "墙砖" },
            ],
          },
          {
            id: "furniture",
            name: "家具",
            products: [
              { iconClass: "icon-furniture-sofa", id: "furniture-sofa", name: "沙发" },
              { iconClass: "icon-furniture-bed", id: "furniture-bed", name: "床" },
              { iconClass: "icon-furniture-table", id: "furniture-table", name: "餐桌" },
              { iconClass: "icon-furniture-cabinet", id: "furniture-cabinet", name: "衣柜" },
            ],
          },
        ],
      });
    }
    this.setData({ productPanelVisible: !this.data.productPanelVisible });
  },

  handleSelectProduct(event: WechatMiniprogram.TouchEvent) {
    const productId = String(event.currentTarget.dataset.productId ?? "");
    const productName = String(event.currentTarget.dataset.productName ?? "");
    this.setData({ selectedProductId: productId });
    wx.showToast({ title: `已选择${productName}`, icon: "none", duration: 1200 });
  },

  async handleCreateRenderJob() {
    const plan = this.data.plan;
    const style = this.data.style;

    if (this.data.creating || this.data.loading || this.data.rooms.length === 0) {
      return;
    }

    if (!plan || !style) {
      this.setData({ errorMessage: "请先选择户型和风格" });
      return;
    }

    const idempotencyKey =
      this.data.createJobIdempotencyKey || createIdempotencyKey("miniapp-layout-confirm-render-job");

    this.setData({
      createJobIdempotencyKey: idempotencyKey,
      creating: true,
      errorMessage: "",
    });

    try {
      const job = await createRenderJob(
        {
          plan_id: plan.plan_id,
          room_name_overrides: getSelectedRoomNameOverrides(),
          style_template_id: style.id,
        },
        { idempotencyKey },
      );

      saveLatestRenderJob(job);
      this.setData({ createJobIdempotencyKey: "" });
      await requestRenderDoneSubscription();
      wx.navigateTo({
        url: `/pages/render-wait/index?jobId=${encodeURIComponent(job.id)}`,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "渲染任务创建失败"),
      });
    } finally {
      this.setData({ creating: false });
    }
  },
});
