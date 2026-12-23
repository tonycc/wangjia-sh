import { ref } from "vue";
import { describe, expect, it, vi } from "vitest";
import { parseViewBox, useCanvasViewport } from "./useCanvasViewport";
import { useTouchCanvas, type TouchAction } from "./useTouchCanvas";

function setup(action: TouchAction = "pan") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.getBoundingClientRect = () => new DOMRect(0, 0, 1000, 1000);
  const viewport = useCanvasViewport(ref("0 0 1000 1000"));
  const onDown = vi.fn(() => action);
  const onTap = vi.fn();
  const onRelease = vi.fn((_event: PointerEvent, moved: boolean) => moved);
  const onPinch = vi.fn();
  const touch = useTouchCanvas({ svg: ref(svg), viewport, onDown, onTap, onRelease, onPinch });
  const send = (type: "down" | "move" | "up", id: number, x: number, y: number, pointerType = "touch") => {
    const event = new MouseEvent(`pointer${type}`, { clientX: x, clientY: y, cancelable: true });
    Object.defineProperties(event, { pointerId: { value: id }, pointerType: { value: pointerType }, target: { value: svg } });
    touch[type](event as PointerEvent);
    return event;
  };
  return { touch, viewport, onDown, onTap, onRelease, onPinch, send, box: () => parseViewBox(viewport.viewBox.value) };
}

describe("useTouchCanvas", () => {
  it("ignores the mouse", () => {
    const { send, onDown, touch, box } = setup();
    send("down", 1, 100, 100, "mouse");
    send("move", 1, 300, 100, "mouse");
    send("up", 1, 300, 100, "mouse");
    expect(onDown).not.toHaveBeenCalled();
    expect(touch.isTouch.value).toBe(false);
    expect(box().x).toBe(0);
  });

  it("treats a small movement as a tap and a larger one as panning", () => {
    const { send, onTap, box } = setup();
    send("down", 1, 100, 100);
    send("move", 1, 104, 103);
    send("up", 1, 104, 103);
    expect(onTap).toHaveBeenCalledTimes(1);
    expect(box().x).toBe(0);

    send("down", 1, 100, 100);
    send("move", 1, 200, 100);
    send("up", 1, 200, 100);
    expect(onTap).toHaveBeenCalledTimes(1);
    expect(box().x).toBeLessThan(0);
  });

  it("leaves an owned finger to the caller and reports whether it moved", () => {
    const { send, onRelease, onTap, box } = setup("own");
    send("down", 1, 100, 100);
    send("move", 1, 200, 100);
    send("up", 1, 200, 100);
    expect(onRelease).toHaveBeenLastCalledWith(expect.anything(), true);
    expect(onTap).not.toHaveBeenCalled();
    expect(box().x).toBe(0);
  });

  it("holds back jitter on an owned finger and treats it as a tap", () => {
    const { send, onTap } = setup("own");
    send("down", 1, 100, 100);
    const jitter = vi.spyOn(MouseEvent.prototype, "stopPropagation");
    send("move", 1, 105, 100);
    expect(jitter).toHaveBeenCalledTimes(1);
    send("up", 1, 105, 100);
    expect(onTap).toHaveBeenCalledTimes(1);
    jitter.mockClear();
    send("down", 1, 100, 100);
    jitter.mockClear();
    send("move", 1, 120, 100);
    expect(jitter).not.toHaveBeenCalled();
    jitter.mockRestore();
  });

  it("zooms with two fingers and ignores the one that stays down", () => {
    const { send, onPinch, onDown, onTap, onRelease, viewport, box } = setup("own");
    send("down", 1, 400, 500);
    send("down", 2, 600, 500);
    expect(onPinch).toHaveBeenCalledTimes(1);
    send("move", 1, 300, 500);
    send("move", 2, 700, 500);
    expect(viewport.zoom.value).toBeCloseTo(2, 5);
    send("up", 2, 700, 500);
    const after = box();
    send("move", 1, 100, 100);
    expect(box()).toEqual(after);
    send("up", 1, 100, 100);
    expect(onDown).toHaveBeenCalledTimes(1);
    expect(onTap).not.toHaveBeenCalled();
    expect(onRelease).not.toHaveBeenCalled();

    // 手指全部离开后恢复单指操作
    send("down", 3, 100, 100);
    expect(onDown).toHaveBeenCalledTimes(2);
  });
});
