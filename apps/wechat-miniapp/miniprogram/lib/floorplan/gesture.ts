export type TouchPoint = {
  x: number;
  y: number;
};

type TouchLike = {
  pageX: number;
  pageY: number;
};

export const CANVAS_LONG_PRESS_MS = 280;
export const MIN_CANVAS_SCALE = 0.7;
export const MAX_CANVAS_SCALE = 1.8;
export const TOUCH_ROTATION_SENSITIVITY = 0.34;
export const THREE_TOUCH_PITCH_SENSITIVITY = 0.28;

export function getTouchPoint(touch: TouchLike): TouchPoint {
  return {
    x: touch.pageX,
    y: touch.pageY,
  };
}

export function getTouchDistance(left: TouchPoint, right: TouchPoint): number {
  const deltaX = right.x - left.x;
  const deltaY = right.y - left.y;
  return Math.sqrt(deltaX * deltaX + deltaY * deltaY);
}

export function clampCanvasScale(scale: number): number {
  return Math.max(MIN_CANVAS_SCALE, Math.min(MAX_CANVAS_SCALE, scale));
}

export function normalizeCanvasRotation(rotation: number): number {
  const normalized = rotation % 360;
  return normalized > 180 ? normalized - 360 : normalized < -180 ? normalized + 360 : normalized;
}

// 2D 画布变换:平移(rpx,缩放外层、手指位移 1:1 跟随)+ 缩放 + 旋转。
// 户型确认页用旋转(pan 恒 0),布局页用平移(rotation 恒 0)
export function toCanvasTransformStyle(
  scale: number,
  rotation = 0,
  panX = 0,
  panY = 0,
): string {
  return [
    `transform: translate(${panX.toFixed(1)}rpx, ${panY.toFixed(1)}rpx)` +
      ` scale(${clampCanvasScale(scale).toFixed(2)})` +
      ` rotate(${normalizeCanvasRotation(rotation)}deg)`,
  ].join("; ");
}

// 单指位移超过该阈值(px)即进入拖动,轻点仍视为 tap(选房间)
const DRAG_START_THRESHOLD_PX = 10;

export type ViewportGestureCallbacks = {
  getScale(): number;
  // 双指捏合期间回调，scale 为基于捏合起点换算的目标缩放（未 clamp）。
  onPinchScale(scale: number): void;
  // 进入单指拖动(2D 平移 / 3D 旋转)时回调一次,调用方在此快照基准。
  onRotateBegin(): void;
  // 单指拖动期间回调，delta 为相对触摸起点的位移(px)。
  onRotateMove(deltaX: number, deltaY: number): void;
};

type GestureMode = "idle" | "pending-rotation" | "rotating" | "pinching";

export class ViewportGestureController {
  private mode: GestureMode = "idle";
  private pinchDistance = 0;
  private startPoint: TouchPoint | null = null;
  private startScale = 1;
  private longPressTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly callbacks: ViewportGestureCallbacks) {}

  handleTouchStart(touches: TouchLike[]): void {
    this.clearLongPressTimer();

    if (touches.length >= 2) {
      this.startPinchZoom(touches);
      return;
    }

    if (touches.length !== 1) {
      return;
    }

    this.mode = "pending-rotation";
    this.startPoint = getTouchPoint(touches[0]);
    this.longPressTimer = setTimeout(() => {
      this.startSingleFingerRotation();
    }, CANVAS_LONG_PRESS_MS);
  }

  handleTouchMove(touches: TouchLike[]): void {
    if (touches.length >= 2) {
      if (this.mode !== "pinching") {
        this.startPinchZoom(touches);
      }
      this.updatePinchZoom(touches);
      return;
    }

    if (touches.length !== 1 || !this.startPoint) {
      return;
    }

    const currentPoint = getTouchPoint(touches[0]);
    const deltaX = currentPoint.x - this.startPoint.x;
    const deltaY = currentPoint.y - this.startPoint.y;

    // 位移超阈值立即进入拖动(即拖即动),轻点保持 tap 语义
    if (
      this.mode === "pending-rotation" &&
      Math.hypot(deltaX, deltaY) >= DRAG_START_THRESHOLD_PX
    ) {
      this.startSingleFingerRotation();
    }

    if (this.mode !== "rotating") {
      return;
    }

    this.callbacks.onRotateMove(deltaX, deltaY);
  }

  // 手势结束；返回 true 表示本次触摸已被旋转/缩放消费，随后的 tap 应被忽略。
  handleTouchEnd(): boolean {
    const suppressTap = this.mode === "rotating" || this.mode === "pinching";
    this.clearLongPressTimer();
    this.mode = "idle";
    this.pinchDistance = 0;
    this.startPoint = null;
    return suppressTap;
  }

  dispose(): void {
    this.clearLongPressTimer();
    this.mode = "idle";
  }

  private startSingleFingerRotation(): void {
    if (this.mode !== "pending-rotation") {
      return;
    }

    this.mode = "rotating";
    this.callbacks.onRotateBegin();
  }

  private startPinchZoom(touches: TouchLike[]): void {
    const firstTouch = touches[0];
    const secondTouch = touches[1];

    if (!firstTouch || !secondTouch) {
      return;
    }

    this.clearLongPressTimer();
    this.mode = "pinching";
    this.pinchDistance = getTouchDistance(getTouchPoint(firstTouch), getTouchPoint(secondTouch));
    this.startPoint = null;
    this.startScale = this.callbacks.getScale();
  }

  private updatePinchZoom(touches: TouchLike[]): void {
    const firstTouch = touches[0];
    const secondTouch = touches[1];

    if (!firstTouch || !secondTouch || this.mode !== "pinching") {
      return;
    }

    if (this.pinchDistance <= 0) {
      return;
    }

    const distance = getTouchDistance(getTouchPoint(firstTouch), getTouchPoint(secondTouch));
    this.callbacks.onPinchScale(this.startScale * (distance / this.pinchDistance));
  }

  private clearLongPressTimer(): void {
    if (this.longPressTimer !== null) {
      clearTimeout(this.longPressTimer);
      this.longPressTimer = null;
    }
  }
}
