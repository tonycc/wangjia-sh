import { ref } from "vue";
import { describe, expect, it } from "vitest";
import {
  MAX_CANVAS_ZOOM,
  MIN_CANVAS_ZOOM,
  parseViewBox,
  useCanvasViewport,
} from "./useCanvasViewport";

describe("useCanvasViewport", () => {
  it("keeps base viewBox intact at 100% and clamps zoom within bounds", () => {
    const base = ref("0 -6000 12000 6000");
    const viewport = useCanvasViewport(base);

    expect(viewport.viewBox.value).toBe("0 -6000 12000 6000");
    expect(viewport.zoomPercent.value).toBe(100);

    viewport.zoomIn();
    expect(viewport.zoomPercent.value).toBe(125);
    const zoomed = parseViewBox(viewport.viewBox.value);
    expect(zoomed.width).toBeCloseTo(12000 / 1.25, 2);
    expect(zoomed.height).toBeCloseTo(6000 / 1.25, 2);

    viewport.setZoom(10);
    expect(viewport.zoom.value).toBe(MAX_CANVAS_ZOOM);
    expect(viewport.canZoomIn.value).toBe(false);

    viewport.setZoom(0.1);
    expect(viewport.zoom.value).toBe(MIN_CANVAS_ZOOM);
    expect(viewport.canZoomOut.value).toBe(false);

    viewport.resetView();
    expect(viewport.viewBox.value).toBe("0 -6000 12000 6000");
    expect(viewport.zoomPercent.value).toBe(100);
  });

  it("zooms around mouse cursor focus and pans proportionally", () => {
    const base = ref("0 0 1000 1000");
    const viewport = useCanvasViewport(base);

    const fakeSvg = {
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 500, height: 500 }),
    } as unknown as SVGSVGElement;

    // 光标在 (125, 125) 即 (0.25, 0.25) -> 对应世界点 (250, 250)
    viewport.handleWheel(
      { deltaY: -120, clientX: 125, clientY: 125 } as WheelEvent,
      fakeSvg,
    );
    expect(viewport.zoom.value).toBeGreaterThan(1);
    const after = parseViewBox(viewport.viewBox.value);
    // 缩放后该光标比例 (0.25, 0.25) 下的世界坐标仍为 (250, 250)
    expect(after.x + 0.25 * after.width).toBeCloseTo(250, 1);
    expect(after.y + 0.25 * after.height).toBeCloseTo(250, 1);

    // 平移测试
    const beforePanX = viewport.panX.value;
    viewport.startPan({ clientX: 100, clientY: 100 } as PointerEvent, fakeSvg);
    viewport.movePan({ clientX: 150, clientY: 100 } as PointerEvent);
    expect(viewport.endPan()).toBe(true);
    expect(viewport.panX.value).toBeLessThan(beforePanX);
    expect(viewport.isPanning.value).toBe(false);
  });

  it("supports threshold-based pan so clicks do not accidentally pan the canvas", () => {
    const base = ref("0 0 1000 1000");
    const viewport = useCanvasViewport(base);
    const fakeSvg = {
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 500, height: 500 }),
    } as unknown as SVGSVGElement;

    // 移动 2px < 4px 阈值：不触发平移
    viewport.beginPan({ clientX: 100, clientY: 100 } as PointerEvent, fakeSvg, { thresholdPx: 4 });
    expect(viewport.hasPanSession()).toBe(true);
    expect(viewport.isPanning.value).toBe(false);
    expect(viewport.movePan({ clientX: 102, clientY: 100 } as PointerEvent)).toBe(false);
    expect(viewport.panX.value).toBe(0);
    expect(viewport.endPan()).toBe(false);

    // 移动 20px >= 4px 阈值：激活平移并更新 viewBox
    viewport.beginPan({ clientX: 100, clientY: 100 } as PointerEvent, fakeSvg, { thresholdPx: 4 });
    expect(viewport.movePan({ clientX: 120, clientY: 110 } as PointerEvent)).toBe(true);
    expect(viewport.isPanning.value).toBe(true);
    expect(viewport.panX.value).toBe(-40);
    expect(viewport.panY.value).toBe(-20);
    expect(viewport.endPan()).toBe(true);
    expect(viewport.hasPanSession()).toBe(false);
  });

  it("converts screen pixels to plan millimetres at the current zoom", () => {
    const viewport = useCanvasViewport(ref("0 0 12000 6000"));
    expect(viewport.worldPerPixel({ width: 1000, height: 1000 })).toBe(12);
    expect(viewport.worldPerPixel({ width: 1000, height: 250 })).toBe(24);
    viewport.setZoom(2);
    expect(viewport.worldPerPixel({ width: 1000, height: 1000 })).toBe(6);
  });
});
