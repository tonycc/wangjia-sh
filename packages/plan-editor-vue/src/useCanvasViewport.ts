import { computed, ref, type Ref } from "vue";

export const MIN_CANVAS_ZOOM = 0.5;
export const MAX_CANVAS_ZOOM = 4;
export const BUTTON_ZOOM_STEP = 0.25;
export const WHEEL_ZOOM_FACTOR = 1.15;

export interface ParsedViewBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export function parseViewBox(raw: string | undefined | null): ParsedViewBox {
  if (!raw) return { x: 0, y: 0, width: 1000, height: 1000 };
  const parts = raw.trim().split(/\s+/).map(Number);
  if (parts.length === 4 && parts.every((n) => Number.isFinite(n)) && parts[2] > 0 && parts[3] > 0) {
    return { x: parts[0], y: parts[1], width: parts[2], height: parts[3] };
  }
  return { x: 0, y: 0, width: 1000, height: 1000 };
}

function clampZoom(value: number): number {
  return Math.max(MIN_CANVAS_ZOOM, Math.min(MAX_CANVAS_ZOOM, Math.round(value * 1000) / 1000));
}

interface ClientPoint {
  x: number;
  y: number;
}

interface PinchSession {
  distance: number;
  zoom: number;
  /** 两指中点对应的图纸位置，缩放过程中始终在两指中间。 */
  focus: ClientPoint;
}

interface PanSession {
  startClientX: number;
  startClientY: number;
  startPanX: number;
  startPanY: number;
  worldPerPx: number;
  thresholdPx: number;
  activated: boolean;
}

/** 户型图 SVG 视口缩放与平移状态（基于 viewBox 变换，与 getScreenCTM 坐标换算完全一致）。 */
export function useCanvasViewport(baseViewBox: Readonly<Ref<string | null | undefined>>) {
  const zoom = ref(1);
  const panX = ref(0);
  const panY = ref(0);
  const isPanning = ref(false);
  let panSession: PanSession | null = null;
  let pinchSession: PinchSession | null = null;

  const parsedBase = computed(() => parseViewBox(baseViewBox.value));

  const activeBox = computed<ParsedViewBox>(() => {
    const base = parsedBase.value;
    const width = base.width / zoom.value;
    const height = base.height / zoom.value;
    const cx = base.x + base.width / 2 + panX.value;
    const cy = base.y + base.height / 2 + panY.value;
    return {
      x: cx - width / 2,
      y: cy - height / 2,
      width,
      height,
    };
  });

  const viewBox = computed(() => {
    if (
      baseViewBox.value
      && Math.abs(zoom.value - 1) < 1e-6
      && Math.abs(panX.value) < 1e-6
      && Math.abs(panY.value) < 1e-6
    ) {
      return baseViewBox.value;
    }
    const b = activeBox.value;
    return `${b.x} ${b.y} ${b.width} ${b.height}`;
  });

  const zoomPercent = computed(() => Math.round(zoom.value * 100));
  const canZoomIn = computed(() => zoom.value < MAX_CANVAS_ZOOM - 1e-6);
  const canZoomOut = computed(() => zoom.value > MIN_CANVAS_ZOOM + 1e-6);
  const isZoomedOrPanned = computed(
    () =>
      Math.abs(zoom.value - 1) > 1e-6
      || Math.abs(panX.value) > 1e-6
      || Math.abs(panY.value) > 1e-6,
  );

  function setZoom(nextZoomRaw: number, anchorRatio?: { rx: number; ry: number }) {
    const nextZoom = clampZoom(nextZoomRaw);
    if (Math.abs(nextZoom - zoom.value) < 1e-6) return;
    if (anchorRatio) {
      const rx = Math.max(0, Math.min(1, anchorRatio.rx));
      const ry = Math.max(0, Math.min(1, anchorRatio.ry));
      const base = parsedBase.value;
      const before = activeBox.value;
      const focusX = before.x + rx * before.width;
      const focusY = before.y + ry * before.height;
      const nextWidth = base.width / nextZoom;
      const nextHeight = base.height / nextZoom;
      const nextX = focusX - rx * nextWidth;
      const nextY = focusY - ry * nextHeight;
      panX.value = nextX + nextWidth / 2 - (base.x + base.width / 2);
      panY.value = nextY + nextHeight / 2 - (base.y + base.height / 2);
    }
    zoom.value = nextZoom;
  }

  function zoomIn() {
    setZoom(zoom.value + BUTTON_ZOOM_STEP);
  }

  function zoomOut() {
    setZoom(zoom.value - BUTTON_ZOOM_STEP);
  }

  function resetView() {
    zoom.value = 1;
    panX.value = 0;
    panY.value = 0;
  }

  function handleWheel(event: WheelEvent, svgEl: SVGSVGElement | null) {
    if (!Number.isFinite(event.deltaY) || event.deltaY === 0) return;
    const factor = event.deltaY < 0 ? WHEEL_ZOOM_FACTOR : 1 / WHEEL_ZOOM_FACTOR;
    let anchor: { rx: number; ry: number } | undefined;
    if (svgEl) {
      const rect = svgEl.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        anchor = {
          rx: (event.clientX - rect.left) / rect.width,
          ry: (event.clientY - rect.top) / rect.height,
        };
      }
    }
    setZoom(zoom.value * factor, anchor);
  }

  function beginPan(
    event: PointerEvent,
    svgEl: SVGSVGElement | null,
    options?: { thresholdPx?: number },
  ) {
    const thresholdPx = Math.max(0, options?.thresholdPx ?? 0);
    const rect = svgEl?.getBoundingClientRect();
    // 画布按比例居中显示，两个方向的比例相同；手机上画布很窄，分别计算会让拖动跟不上手指。
    const scale = rect && rect.width > 0 && rect.height > 0 ? worldPerPixel(rect) : 1;
    const immediate = thresholdPx <= 0;
    panSession = {
      startClientX: event.clientX,
      startClientY: event.clientY,
      startPanX: panX.value,
      startPanY: panY.value,
      worldPerPx: scale,
      thresholdPx,
      activated: immediate,
    };
    isPanning.value = immediate;
  }

  function startPan(event: PointerEvent, svgEl: SVGSVGElement | null) {
    beginPan(event, svgEl, { thresholdPx: 0 });
  }

  function hasPanSession(): boolean {
    return panSession !== null;
  }

  function movePan(event: PointerEvent): boolean {
    if (!panSession) return false;
    const dx = event.clientX - panSession.startClientX;
    const dy = event.clientY - panSession.startClientY;
    if (!panSession.activated) {
      if (Math.hypot(dx, dy) < panSession.thresholdPx) return false;
      panSession.activated = true;
      isPanning.value = true;
    }
    panX.value = panSession.startPanX - dx * panSession.worldPerPx;
    panY.value = panSession.startPanY - dy * panSession.worldPerPx;
    return true;
  }

  function endPan(): boolean {
    const didPan = Boolean(panSession?.activated);
    panSession = null;
    isPanning.value = false;
    return didPan;
  }

  function beginPinch(a: ClientPoint, b: ClientPoint, svgEl: SVGSVGElement) {
    endPan();
    const rect = svgEl.getBoundingClientRect();
    const box = activeBox.value;
    const scale = worldPerPixel(rect);
    pinchSession = {
      distance: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)),
      zoom: zoom.value,
      focus: {
        x: box.x + box.width / 2 + ((a.x + b.x) / 2 - rect.left - rect.width / 2) * scale,
        y: box.y + box.height / 2 + ((a.y + b.y) / 2 - rect.top - rect.height / 2) * scale,
      },
    };
  }

  function movePinch(a: ClientPoint, b: ClientPoint, svgEl: SVGSVGElement) {
    if (!pinchSession) return;
    const { distance, focus } = pinchSession;
    zoom.value = clampZoom(pinchSession.zoom * (Math.hypot(a.x - b.x, a.y - b.y) / distance));
    const rect = svgEl.getBoundingClientRect();
    const base = parsedBase.value;
    const scale = worldPerPixel(rect);
    panX.value = focus.x - ((a.x + b.x) / 2 - rect.left - rect.width / 2) * scale - (base.x + base.width / 2);
    panY.value = focus.y - ((a.y + b.y) / 2 - rect.top - rect.height / 2) * scale - (base.y + base.height / 2);
  }

  function endPinch() {
    pinchSession = null;
  }

  /** 当前缩放下屏幕 1px 对应的图纸毫米数；画布按比例居中显示，取较大的一边。 */
  function worldPerPixel(size: { width: number; height: number }): number {
    const box = activeBox.value;
    if (size.width <= 0 || size.height <= 0) return box.width / 1000;
    return Math.max(box.width / size.width, box.height / size.height);
  }

  return {
    zoom,
    panX,
    panY,
    isPanning,
    activeBox,
    viewBox,
    zoomPercent,
    canZoomIn,
    canZoomOut,
    isZoomedOrPanned,
    setZoom,
    zoomIn,
    zoomOut,
    resetView,
    handleWheel,
    beginPan,
    startPan,
    hasPanSession,
    movePan,
    endPan,
    beginPinch,
    movePinch,
    endPinch,
    worldPerPixel,
  };
}
