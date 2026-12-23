export const CARDINAL_SNAP_THRESHOLD_DEG = 3;
export const SHIFT_SNAP_STEP_DEG = 15;

const CARDINAL_ANGLES = [0, 90, 180, 270] as const;

export interface Point2D {
  x: number;
  y: number;
}

export interface DragRotationParams {
  startRotation: number;
  center: Point2D;
  startPoint: Point2D;
  currentPoint: Point2D;
  shiftKey?: boolean;
  altKey?: boolean;
}

export interface RotateHandleGeometry {
  stemStartY: number;
  cy: number;
  r: number;
}

export function normalizeAngle(deg: number): number {
  if (!Number.isFinite(deg)) return 0;
  const rounded = ((Math.round(deg) % 360) + 360) % 360;
  return rounded === 0 ? 0 : rounded;
}

function angularDistance(a: number, b: number): number {
  const diff = Math.abs(a - b) % 360;
  return diff > 180 ? 360 - diff : diff;
}

export function computeDragRotation(params: DragRotationParams): number {
  const { startRotation, center, startPoint, currentPoint, shiftKey = false, altKey = false } = params;
  const startDx = startPoint.x - center.x;
  const startDy = startPoint.y - center.y;
  const curDx = currentPoint.x - center.x;
  const curDy = currentPoint.y - center.y;
  if (Math.hypot(startDx, startDy) < 1 || Math.hypot(curDx, curDy) < 1) {
    return normalizeAngle(startRotation);
  }

  const startAngle = Math.atan2(startDy, startDx) * (180 / Math.PI);
  const currentAngle = Math.atan2(curDy, curDx) * (180 / Math.PI);
  const raw = startRotation + (currentAngle - startAngle);

  if (shiftKey) {
    return normalizeAngle(Math.round(raw / SHIFT_SNAP_STEP_DEG) * SHIFT_SNAP_STEP_DEG);
  }

  if (!altKey) {
    const wrapped = ((raw % 360) + 360) % 360;
    for (const cardinal of CARDINAL_ANGLES) {
      if (angularDistance(wrapped, cardinal) <= CARDINAL_SNAP_THRESHOLD_DEG) {
        return cardinal;
      }
    }
  }

  return normalizeAngle(raw);
}

/** minRadius 用于触屏：图纸缩得很小时仍能按住。 */
export function rotateHandleGeometry(
  item: { width: number; depth: number },
  minRadius = 0,
): RotateHandleGeometry {
  const minSide = Math.min(item.width, item.depth);
  const stemStartY = item.depth / 2;
  const r = Math.max(minRadius, 105, Math.min(140, minSide * 0.12));
  const stemLen = Math.max(280, r * 2.2, Math.min(400, minSide * 0.34));
  return {
    stemStartY,
    cy: stemStartY + stemLen,
    r,
  };
}
