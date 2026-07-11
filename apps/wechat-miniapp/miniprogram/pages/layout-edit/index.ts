// 布局调整页(LI-3 / P1):几何俯视图(房间上色+标注)+ 家具图标可拖 + 客户端校验 + 提交覆盖。
// 房间/家具用房间局部坐标(与后端一致),渲染时 +origin_world → 世界 → stage(等比居中)。
import {
  buildGeometryBounds,
  expandBounds,
  type GeometryBounds,
  type Point2D,
} from "../../lib/floorplan/geometry";
import {
  EDIT_STAGE_HEIGHT,
  EDIT_STAGE_WIDTH,
  furnitureRender,
  roomRender,
  snapOrientation,
  stageTransform,
  toEditable,
  toOverrideItem,
  validateFurniture,
  type EditableFurniture,
  type FurnitureRender,
} from "../../lib/floorplan/furniture-edit";
import {
  getErrorMessage,
  getStructureLayout,
  saveLayoutOverride,
  type SaveLayoutOverrideRequest,
  type StructureLayout,
} from "../../services/api";

interface RenderRoom {
  roomId: string;
  label: string;
  area: string;
  clip: string;
  labelStyle: string;
  edges: string[];
  items: FurnitureRender[];
}
interface EditRoom {
  roomId: string;
  label: string;
  originX: number;
  originY: number;
  polygonLocal: Point2D[];
  items: EditableFurniture[];
}
interface DragState {
  roomIndex: number;
  itemIndex: number;
  startPxX: number;
  startPxY: number;
  startXMm: number;
  startYMm: number;
}

Page({
  data: {
    loading: true,
    saving: false,
    errorText: "",
    stageWidth: EDIT_STAGE_WIDTH,
    stageHeight: EDIT_STAGE_HEIGHT,
    rooms: [] as RenderRoom[],
  },

  snapshotId: "",
  revision: 0,
  bounds: null as GeometryBounds | null,
  editRooms: [] as EditRoom[],
  rpxPerPx: 2,
  drag: null as DragState | null,

  onLoad(query: Record<string, string | undefined>): void {
    this.snapshotId = (query && query.snapshotId) || "";
    const info = wx.getWindowInfo();
    this.rpxPerPx = 750 / (info.windowWidth || 375);
    if (!this.snapshotId) {
      this.setData({ loading: false, errorText: "缺少结构快照参数" });
      return;
    }
    void this.loadLayout();
  },

  async loadLayout(): Promise<void> {
    this.setData({ loading: true, errorText: "" });
    try {
      const layout = await getStructureLayout(this.snapshotId);
      this.revision = layout.layout_revision;
      this.buildEditState(layout);
    } catch (error) {
      this.setData({ loading: false, errorText: getErrorMessage(error, "加载布局失败") });
    }
  },

  buildEditState(layout: StructureLayout): void {
    const worldPolys: Point2D[][] = layout.rooms.map((room) =>
      (room.polygon ?? []).map((p) => ({
        x: room.origin_world_x + p[0],
        y: room.origin_world_y + p[1],
      })),
    );
    const rawBounds = buildGeometryBounds(worldPolys);
    if (!rawBounds) {
      this.setData({ loading: false, errorText: "结构无有效房间" });
      return;
    }
    this.bounds = expandBounds(rawBounds);
    this.editRooms = layout.rooms.map((room) => ({
      roomId: room.room_id,
      label: room.room_label,
      originX: room.origin_world_x,
      originY: room.origin_world_y,
      polygonLocal: (room.polygon ?? []).map((p) => ({ x: p[0], y: p[1] })),
      items: room.items.map(toEditable),
    }));
    this.setData({ loading: false, rooms: this.renderRooms() });
  },

  renderRooms(): RenderRoom[] {
    const bounds = this.bounds as GeometryBounds;
    return this.editRooms.map((room) => {
      const rr = roomRender(
        room.roomId, room.label, room.polygonLocal, room.originX, room.originY, bounds,
      );
      const invalid = new Set(
        validateFurniture(room.items, room.polygonLocal).map((v) => v.slotId),
      );
      const items = room.items.map((item) =>
        furnitureRender(item, room.originX, room.originY, bounds, invalid.has(item.slotId)),
      );
      return {
        roomId: rr.roomId, label: rr.label, area: rr.area,
        clip: rr.clip, labelStyle: rr.labelStyle, edges: rr.edges, items,
      };
    });
  },

  onItemTouchStart(e: WechatMiniprogram.TouchEvent): void {
    const dataset = e.currentTarget.dataset as { room: number; item: number };
    const touch = e.touches[0];
    const item = this.editRooms[dataset.room].items[dataset.item];
    this.drag = {
      roomIndex: dataset.room,
      itemIndex: dataset.item,
      startPxX: touch.clientX,
      startPxY: touch.clientY,
      startXMm: item.xMm,
      startYMm: item.yMm,
    };
  },

  onItemTouchMove(e: WechatMiniprogram.TouchEvent): void {
    if (!this.drag || !this.bounds) {
      return;
    }
    const touch = e.touches[0];
    const { scale } = stageTransform(this.bounds); // 等比:世界 mm = stage rpx / scale
    const dWorldX = ((touch.clientX - this.drag.startPxX) * this.rpxPerPx) / scale;
    // 屏幕 y 向下、世界 y 向北(展示层已翻转),手指下移 = 世界 y 减小
    const dWorldY = -((touch.clientY - this.drag.startPxY) * this.rpxPerPx) / scale;
    const item = this.editRooms[this.drag.roomIndex].items[this.drag.itemIndex];
    item.xMm = this.drag.startXMm + dWorldX;
    item.yMm = this.drag.startYMm + dWorldY;
    this.setData({ rooms: this.renderRooms() });
  },

  onItemTouchEnd(): void {
    if (!this.drag) {
      return;
    }
    const room = this.editRooms[this.drag.roomIndex];
    const item = room.items[this.drag.itemIndex];
    item.orientationDeg = snapOrientation(item.xMm, item.yMm, room.polygonLocal); // 落位自动贴墙
    this.drag = null;
    this.setData({ rooms: this.renderRooms() });
  },

  async onConfirm(): Promise<void> {
    this.setData({ saving: true, errorText: "" });
    const body: SaveLayoutOverrideRequest = {
      expected_revision: this.revision,
      rooms: this.editRooms.map((room) => ({
        room_id: room.roomId,
        items: room.items.map(toOverrideItem),
      })),
    };
    try {
      const updated = await saveLayoutOverride(this.snapshotId, body);
      this.revision = updated.layout_revision;
      wx.showToast({ title: "布局已保存", icon: "success" });
      setTimeout(() => wx.navigateBack(), 800);
    } catch (error) {
      // 服务端 422(出界/压门/重叠)/409(版本冲突)→ 展示后端消息
      this.setData({ errorText: getErrorMessage(error, "保存失败,请检查家具摆位") });
    } finally {
      this.setData({ saving: false });
    }
  },

  onCancel(): void {
    wx.navigateBack();
  },
});
