export type Point2D = {
  x: number;
  y: number;
};

export type GeometryBounds = {
  maxX: number;
  maxY: number;
  minX: number;
  minY: number;
};

export type Segment2D = {
  p0: Point2D;
  p1: Point2D;
};

const GEOMETRY_PADDING_RATIO = 0.04;

export function pointsEqual(left: Point2D, right: Point2D): boolean {
  return Math.abs(left.x - right.x) < 0.001 && Math.abs(left.y - right.y) < 0.001;
}

export function pushPoint(points: Point2D[], point: Point2D): void {
  const lastPoint = points[points.length - 1];

  if (!lastPoint || !pointsEqual(lastPoint, point)) {
    points.push(point);
  }
}

export function buildGeometryBounds(pointGroups: Point2D[][]): GeometryBounds | null {
  const points = pointGroups.flat();

  if (points.length === 0) {
    return null;
  }

  return {
    maxX: Math.max(...points.map((point) => point.x)),
    maxY: Math.max(...points.map((point) => point.y)),
    minX: Math.min(...points.map((point) => point.x)),
    minY: Math.min(...points.map((point) => point.y)),
  };
}

export function expandBounds(bounds: GeometryBounds): GeometryBounds {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  const padX = width * GEOMETRY_PADDING_RATIO;
  const padY = height * GEOMETRY_PADDING_RATIO;
  return {
    maxX: bounds.maxX + padX,
    maxY: bounds.maxY + padY,
    minX: bounds.minX - padX,
    minY: bounds.minY - padY,
  };
}

export function toBounds(points: Point2D[]): GeometryBounds | null {
  return buildGeometryBounds([points]);
}

export function toSegments(points: Point2D[]): Segment2D[] {
  const segments: Segment2D[] = [];

  for (let index = 1; index < points.length; index += 1) {
    const p0 = points[index - 1];
    const p1 = points[index];

    if (!pointsEqual(p0, p1)) {
      segments.push({ p0, p1 });
    }
  }

  return segments;
}
