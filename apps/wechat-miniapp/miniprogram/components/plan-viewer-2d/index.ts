import type { ConfirmRoom, PlanElement, PlanLine, PlanOpening } from "../../lib/floorplan/plan-view";
import {
  clampCanvasScale,
  normalizeCanvasRotation,
  toCanvasTransformStyle,
  TOUCH_ROTATION_SENSITIVITY,
  ViewportGestureController,
} from "../../lib/floorplan/gesture";

type PlanViewerState = {
  gesture: ViewportGestureController | null;
  rotation: number;
  rotationBase: number;
  suppressNextRoomTap: boolean;
};

// 组件实例私有状态（手势控制器等不可序列化对象不放入 data）。
const stateMap = new WeakMap<object, PlanViewerState>();

function getState(component: object): PlanViewerState {
  let state = stateMap.get(component);

  if (!state) {
    state = {
      gesture: null,
      rotation: 0,
      rotationBase: 0,
      suppressNextRoomTap: false,
    };
    stateMap.set(component, state);
  }

  return state;
}

Component({
  properties: {
    openingSegments: {
      type: Array,
      value: [] as PlanOpening[],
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
    transformStyle: toCanvasTransformStyle(1, 0),
  },

  observers: {
    scale() {
      this.applyTransform();
    },
  },

  lifetimes: {
    attached() {
      const state = getState(this);
      state.gesture = new ViewportGestureController({
        getScale: () => this.properties.scale,
        onPinchScale: (scale) => {
          this.triggerEvent("scalechange", { scale: clampCanvasScale(scale) });
        },
        onRotateBegin: () => {
          state.rotationBase = state.rotation;
        },
        onRotateMove: (deltaX) => {
          state.rotation = normalizeCanvasRotation(
            state.rotationBase + deltaX * TOUCH_ROTATION_SENSITIVITY,
          );
          this.applyTransform();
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
      this.setData({
        transformStyle: toCanvasTransformStyle(this.properties.scale, getState(this).rotation),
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
