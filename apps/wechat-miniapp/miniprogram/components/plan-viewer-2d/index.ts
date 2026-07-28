import type {
  ConfirmRoom,
  PlanCameraMarker,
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

type CameraDragState = {
  id: string;
  role: string;
  presetIndex: number | null;
  handle: "eye" | "target";
  startX: number;
  startY: number;
  dragging: boolean;
  lastStageDx: number;
  lastStageDy: number;
};

type PlanViewerState = {
  cameraDrag: CameraDragState | null;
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
// 机位拖拽启动阈值(舞台 rpx):小于此位移按点选处理
const CAMERA_DRAG_THRESHOLD_RPX = 12;

const stateMap = new WeakMap<object, PlanViewerState>();

function getState(component: object): PlanViewerState {
  let state = stateMap.get(component);

  if (!state) {
    state = {
      cameraDrag: null,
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
    // blueprint = 户型确认(默认制图风);decor = 布局预览彩平风
    theme: {
      type: String,
      value: "blueprint",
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
    // 机位标记层(效果图平面选版):空数组=无机位层,行为与现状完全一致
    cameraMarkers: {
      type: Array,
      value: [] as PlanCameraMarker[],
    },
    // 机位交互:tap = 仅点选;adjust = 选中标记可拖圆点/朝向线微调
    cameraInteraction: {
      type: String,
      value: "tap",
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

    // ── 机位标记触控(受控组件:只上报事件,不回写 markers) ──
    // 手势仲裁:命中圆点/朝向线即消费整段手势(catch* 阻止冒泡到画布手势);
    // 位移超过阈值且标记可交互才进入拖拽,否则 touchend 按点选上报
    handleCameraTouchStart(event: WechatMiniprogram.TouchEvent) {
      const dataset = event.currentTarget.dataset as {
        id?: string;
        role?: string;
        presetIndex?: number | null;
        handle?: "eye" | "target";
      };
      const touch = event.touches[0];

      if (!dataset.id || !touch) {
        return;
      }

      getState(this).cameraDrag = {
        id: dataset.id,
        role: dataset.role ?? "preset",
        presetIndex:
          dataset.presetIndex === null || dataset.presetIndex === undefined
            ? null
            : Number(dataset.presetIndex),
        handle: dataset.handle ?? "eye",
        startX: touch.clientX,
        startY: touch.clientY,
        dragging: false,
        lastStageDx: 0,
        lastStageDy: 0,
      };
    },

    handleCameraTouchMove(event: WechatMiniprogram.TouchEvent) {
      const state = getState(this);
      const drag = state.cameraDrag;
      const touch = event.touches[0];

      if (!drag || !touch) {
        return;
      }

      // 屏幕累计位移 → 舞台累计位移(与家具拖拽同公式:逆旋转 + 逆缩放)
      const scale = clampCanvasScale(this.properties.scale);
      const rotationRad = (state.rotation * Math.PI) / 180;
      const rpxX = (touch.clientX - drag.startX) * state.rpxPerPx;
      const rpxY = (touch.clientY - drag.startY) * state.rpxPerPx;
      const stageDx = (rpxX * Math.cos(rotationRad) + rpxY * Math.sin(rotationRad)) / scale;
      const stageDy = (-rpxX * Math.sin(rotationRad) + rpxY * Math.cos(rotationRad)) / scale;

      if (!drag.dragging) {
        if (this.properties.cameraInteraction !== "adjust") {
          return;
        }
        if (Math.hypot(stageDx, stageDy) < CAMERA_DRAG_THRESHOLD_RPX) {
          return;
        }
        const marker = (this.properties.cameraMarkers as PlanCameraMarker[]).find(
          (item) => item.id === drag.id,
        );
        if (!marker?.interactive) {
          return; // 出图标记(interactive=false)只点选,不拖拽
        }
        drag.dragging = true;
        this.triggerEvent("cameradrag", {
          id: drag.id,
          role: drag.role,
          handle: drag.handle,
          phase: "start",
          stageDx: 0,
          stageDy: 0,
        });
      }

      drag.lastStageDx = stageDx;
      drag.lastStageDy = stageDy;
      this.triggerEvent("cameradrag", {
        id: drag.id,
        role: drag.role,
        handle: drag.handle,
        phase: "move",
        stageDx,
        stageDy,
      });
    },

    handleCameraTouchEnd() {
      const state = getState(this);
      const drag = state.cameraDrag;

      if (!drag) {
        return;
      }

      state.cameraDrag = null;
      if (drag.dragging) {
        this.triggerEvent("cameradrag", {
          id: drag.id,
          role: drag.role,
          handle: drag.handle,
          phase: "end",
          stageDx: drag.lastStageDx,
          stageDy: drag.lastStageDy,
        });
        return;
      }
      this.triggerEvent("cameratap", {
        id: drag.id,
        role: drag.role,
        presetIndex: drag.presetIndex,
      });
    },
  },
});
