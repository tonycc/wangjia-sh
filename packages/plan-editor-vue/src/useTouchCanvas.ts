import { ref, type Ref } from "vue";
import type { useCanvasViewport } from "./useCanvasViewport";

/** 手指移动超过这个距离才算移动画面，否则是点按。 */
const TAP_SLOP_PX = 8;

/**
 * 手指按下后由谁处理：pass 交给图形自己的事件（如缩放手柄），
 * own 由使用方接管后续移动、没移动则算点按，pan 移动画面、没移动则算点按。
 */
export type TouchAction = "pass" | "own" | "pan";

interface TouchCanvasOptions {
  svg: Ref<SVGSVGElement | null>;
  viewport: ReturnType<typeof useCanvasViewport>;
  onDown: (event: PointerEvent) => TouchAction;
  onTap: (event: PointerEvent, target: Element) => void;
  /** own 的手指松开；moved 表示移动过。返回 true 表示已处理，不再当作点按。 */
  onRelease: (event: PointerEvent, moved: boolean) => boolean;
  /** 第二根手指按下，放弃进行中的单指操作。 */
  onPinch: () => void;
}

/** 触屏手势：单指点按、移动画面，双指缩放和平移。鼠标事件不经过这里。处理函数须挂在捕获阶段。 */
export function useTouchCanvas({ svg, viewport, onDown, onTap, onRelease, onPinch }: TouchCanvasOptions) {
  /** 最近一次是否用触屏操作；决定手柄大小等。 */
  const isTouch = ref(typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches);
  const fingers = new Map<number, { x: number; y: number }>();
  let action: TouchAction | null = null;
  let start = { x: 0, y: 0 };
  let target: Element | null = null;
  let moved = false;
  /** 双指操作后，所有手指离开前不再响应单指。 */
  let pinching = false;

  const pair = () => [...fingers.values()].slice(0, 2);

  function down(event: PointerEvent) {
    isTouch.value = event.pointerType === "touch";
    if (!isTouch.value || !svg.value) return;
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (fingers.size > 1 || pinching) {
      event.stopPropagation();
      if (fingers.size === 2) {
        action = null;
        pinching = true;
        onPinch();
        const [a, b] = pair();
        viewport.beginPinch(a, b, svg.value);
      }
      return;
    }
    action = onDown(event);
    if (action === "pass") return;
    event.stopPropagation();
    event.preventDefault();
    start = { x: event.clientX, y: event.clientY };
    target = event.target as Element;
    moved = false;
    svg.value.setPointerCapture?.(event.pointerId);
    if (action === "pan") viewport.beginPan(event, svg.value, { thresholdPx: TAP_SLOP_PX });
  }

  function move(event: PointerEvent) {
    if (!fingers.has(event.pointerId) || !svg.value) return;
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pinching) {
      event.stopPropagation();
      if (fingers.size > 1) {
        const [a, b] = pair();
        viewport.movePinch(a, b, svg.value);
      }
      return;
    }
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) >= TAP_SLOP_PX) moved = true;
    if (action === "pan") {
      event.stopPropagation();
      viewport.movePan(event);
    }
    // 轻点时手指会抖动，超过阈值才交给使用方移动。
    if (action === "own" && !moved) event.stopPropagation();
  }

  function up(event: PointerEvent) {
    if (!fingers.delete(event.pointerId)) return;
    if (pinching) {
      event.stopPropagation();
      if (fingers.size < 2) viewport.endPinch();
      if (fingers.size === 0) pinching = false;
      return;
    }
    const finished = action;
    action = null;
    if (finished === "own") {
      if (onRelease(event, moved)) return;
    } else if (finished === "pan") {
      event.stopPropagation();
      viewport.endPan();
    } else return;
    if (!moved && event.type === "pointerup" && target) onTap(event, target);
  }

  return { isTouch, down, move, up };
}
