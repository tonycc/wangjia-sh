import type {
  ConfirmRoom,
  PlanDimension,
  PlanElement,
  PlanFurniture,
  PlanLine,
  PlanOpening,
} from "../../lib/floorplan/plan-view";
import {
  clampCanvasScale,
  normalizeCanvasRotation,
  toCanvasTransformStyle,
  TOUCH_ROTATION_SENSITIVITY,
  ViewportGestureController,
} from "../../lib/floorplan/gesture";

type FurnitureDragState = {
  fid: string;
  lastX: number;
  lastY: number;
};

type PlanViewerState = {
  furnitureDrag: FurnitureDragState | null;
  gesture: ViewportGestureController | null;
  panBaseX: number;
  panBaseY: number;
  panX: number;
  panY: number;
  rotation: number;
  rotationBase: number;
  rpxPerPx: number;
  suppressNextRoomTap: boolean;
};

// 组件实例私有状态（手势控制器等不可序列化对象不放入 data）。
const stateMap = new WeakMap<object, PlanViewerState>();

function getState(component: object): PlanViewerState {
  let state = stateMap.get(component);

  if (!state) {
    state = {
      furnitureDrag: null,
      gesture: null,
      panBaseX: 0,
      panBaseY: 0,
      panX: 0,
      panY: 0,
      rotation: 0,
      rotationBase: 0,
      rpxPerPx: 2,
      suppressNextRoomTap: false,
    };
    stateMap.set(component, state);
  }

  return state;
}

Component({
  properties: {
    // 聚焦单空间时的宽/深尺寸标注
    dimensions: {
      type: Array,
      value: [] as PlanDimension[],
    },
    // 单指拖动手势:rotate = 旋转画布(户型确认页);pan = 平移画布(布局页)
    gesture: {
      type: String,
      value: "rotate",
    },
    // 编辑模式:家具可拖拽,位移经 furnituredrag 事件回传页面
    editable: {
      type: Boolean,
      value: false,
    },
    furniture: {
      type: Array,
      value: [] as PlanFurniture[],
    },
    openingSegments: {
      type: Array,
      value: [] as PlanOpening[],
    },
    // draft = 本地低清/SVG 占位图；final = 已预加载的俯视贴图彩平图
    presentation: {
      type: String,
      value: "final",
    },
    // blueprint = 户型确认(默认制图风);decor = 布局预览彩平风
    theme: {
      type: String,
      value: "blueprint",
    },
    // 彩平图视觉配方，只影响材质和家具调色，不影响几何。
    decorStyle: {
      type: String,
      value: "modern-minimal",
    },
    rooms: {
      type: Array,
      value: [] as ConfirmRoom[],
    },
    scale: {
      type: Number,
      value: 1,
    },
    selectedRoomId: {
      type: String,
      value: "",
    },
    structureElements: {
      type: Array,
      value: [] as PlanElement[],
    },
    wallSegments: {
      type: Array,
      value: [] as PlanLine[],
    },
  },

  data: {
    // 远程家具贴图加载失败的项(回退本地 SVG)
    photoFailed: {} as Record<string, boolean>,
    transformStyle: toCanvasTransformStyle(1, 0),
  },

  observers: {
    scale() {
      this.applyTransform();
    },

    // 视图数据更换(重新加载/切换聚焦空间)时平移复位,避免新视图带着旧偏移
    rooms() {
      const state = getState(this);
      state.panX = 0;
      state.panY = 0;
      this.applyTransform();
    },
  },

  lifetimes: {
    attached() {
      const state = getState(this);
      state.rpxPerPx = 750 / (wx.getWindowInfo().windowWidth || 375);
      state.gesture = new ViewportGestureController({
        getScale: () => this.properties.scale,
        onPinchScale: (scale) => {
          this.triggerEvent("scalechange", { scale: clampCanvasScale(scale) });
        },
        onRotateBegin: () => {
          state.panBaseX = state.panX;
          state.panBaseY = state.panY;
          state.rotationBase = state.rotation;
        },
        // 单指拖动:pan 模式平移画布(布局页,无旋转),rotate 模式旋转画布(户型页);
        // none(效果图平面选版单空间全览)不响应单指手势
        onRotateMove: (deltaX, deltaY) => {
          if (this.properties.gesture === "pan") {
            state.panX = state.panBaseX + deltaX * state.rpxPerPx;
            state.panY = state.panBaseY + deltaY * state.rpxPerPx;
            this.applyTransform();
          } else if (this.properties.gesture === "rotate") {
            state.rotation = normalizeCanvasRotation(
              state.rotationBase + deltaX * TOUCH_ROTATION_SENSITIVITY,
            );
            this.applyTransform();
          }
        },
      });
      this.applyTransform();
    },

    detached() {
      getState(this).gesture?.dispose();
      stateMap.delete(this);
    },
  },

  methods: {
    applyTransform() {
      const state = getState(this);
      this.setData({
        transformStyle: toCanvasTransformStyle(
          this.properties.scale,
          state.rotation,
          state.panX,
          state.panY,
        ),
      });
    },

    handleViewportTouchStart(event: WechatMiniprogram.TouchEvent) {
      getState(this).gesture?.handleTouchStart(event.touches);
    },

    handleViewportTouchMove(event: WechatMiniprogram.TouchEvent) {
      getState(this).gesture?.handleTouchMove(event.touches);
    },

    handleViewportTouchEnd() {
      const state = getState(this);
      state.suppressNextRoomTap = state.gesture?.handleTouchEnd() ?? false;
    },

    // 远程贴图加载失败:该项回退本地 SVG 图标
    handleFurnitureIconError(event: WechatMiniprogram.TouchEvent) {
      const fid = String(event.currentTarget.dataset.fid ?? "");

      if (fid && !this.data.photoFailed[fid]) {
        this.setData({ [`photoFailed.${fid}`]: true });
      }
    },

    // 家具拖拽:屏幕位移 → 舞台位移(逆旋转、逆缩放),页面负责换算世界坐标与校验
    handleFurnitureTouchStart(event: WechatMiniprogram.TouchEvent) {
      if (!this.properties.editable) {
        return;
      }

      const fid = String(event.currentTarget.dataset.fid ?? "");
      const touch = event.touches[0];

      if (!fid || !touch) {
        return;
      }

      getState(this).furnitureDrag = {
        fid,
        lastX: touch.clientX,
        lastY: touch.clientY,
      };
    },

    handleFurnitureTouchMove(event: WechatMiniprogram.TouchEvent) {
      const state = getState(this);
      const drag = state.furnitureDrag;
      const touch = event.touches[0];

      if (!drag || !touch) {
        return;
      }

      const deltaPxX = touch.clientX - drag.lastX;
      const deltaPxY = touch.clientY - drag.lastY;
      drag.lastX = touch.clientX;
      drag.lastY = touch.clientY;

      // 屏幕位移 → 舞台位移:逆旋转(pan 模式下 rotation 恒 0 自动退化)+ 逆缩放
      const scale = clampCanvasScale(this.properties.scale);
      const rotationRad = (state.rotation * Math.PI) / 180;
      const rpxX = deltaPxX * state.rpxPerPx;
      const rpxY = deltaPxY * state.rpxPerPx;
      this.triggerEvent("furnituredrag", {
        id: drag.fid,
        phase: "move",
        stageDx: (rpxX * Math.cos(rotationRad) + rpxY * Math.sin(rotationRad)) / scale,
        stageDy: (-rpxX * Math.sin(rotationRad) + rpxY * Math.cos(rotationRad)) / scale,
      });
    },

    handleFurnitureTouchEnd() {
      const state = getState(this);
      const drag = state.furnitureDrag;

      if (!drag) {
        return;
      }

      state.furnitureDrag = null;
      this.triggerEvent("furnituredrag", {
        id: drag.fid,
        phase: "end",
        stageDx: 0,
        stageDy: 0,
      });
    },

    handleSelectRoom(event: WechatMiniprogram.TouchEvent) {
      const state = getState(this);

      if (state.suppressNextRoomTap) {
        state.suppressNextRoomTap = false;
        return;
      }

      const roomId = String(event.currentTarget.dataset.roomId ?? "");

      if (!roomId) {
        return;
      }

      this.triggerEvent("roomtap", { roomId });
    },

  },
});
