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

// 留白需容得下贴边外开的门弧符号(弧半径约一个门宽),否则被舞台 overflow 裁断
const GEOMETRY_PADDING_RATIO = 0.07;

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

// 有向面积(shoelace),取 Math.abs 得多边形面积
export function polygonArea(points: Point2D[]): number {
  let sum = 0;

  for (let index = 0; index < points.length; index += 1) {
    const current = points[index];
    const next = points[(index + 1) % points.length];
    sum += current.x * next.y - next.x * current.y;
  }

  return sum / 2;
}

export function pointInPolygon(point: Point2D, polygon: Point2D[]): boolean {
  let inside = false;

  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i, i += 1) {
    const a = polygon[i];
    const b = polygon[j];
    if (
      a.y > point.y !== b.y > point.y &&
      point.x < ((b.x - a.x) * (point.y - a.y)) / (b.y - a.y) + a.x
    ) {
      inside = !inside;
    }
  }

  return inside;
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

// 排除 origin 位于边上时的零距离自交(容差 ε=1mm)
const RAY_SELF_INTERSECTION_EPSILON_MM = 1;
const RAY_PARALLEL_EPSILON = 1e-6;

function cross2d(ax: number, ay: number, bx: number, by: number): number {
  return ax * by - ay * bx;
}

// 射线求交:origin 沿 angleRad 方向到多边形边界的最近交点距离(mm);无交点返回 null。
// 边界规则:多边形按闭合处理(末点回连首点);origin 位于某条边上时排除与该边的
// 零距离自交(ε=1mm);射线与边共线时取该边近端点距离;射线穿过顶点时共点的两条边
// 各报一次同一距离,取最近即天然去重。机位视野扇形边界裁剪用(render-space-plan)。
export function rayPolygonIntersection(
  origin: Point2D,
  angleRad: number,
  polygon: Point2D[],
): number | null {
  if (polygon.length < 3) {
    return null;
  }
  const dx = Math.cos(angleRad);
  const dy = Math.sin(angleRad);
  let best = Infinity;
  const n = polygon.length;
  for (let i = 0; i < n; i += 1) {
    const a = polygon[i];
    const b = polygon[(i + 1) % n];
    const ex = b.x - a.x;
    const ey = b.y - a.y;
    if (Math.hypot(ex, ey) < 1e-9) {
      continue; // 零长边
    }
    const wx = a.x - origin.x;
    const wy = a.y - origin.y;
    const denom = cross2d(dx, dy, ex, ey);
    if (Math.abs(denom) < RAY_PARALLEL_EPSILON) {
      // 平行:共线(cross(W,D)=A 到射线所在直线的垂距,|D|=1)时取边近端点距离
      if (Math.abs(cross2d(wx, wy, dx, dy)) < RAY_PARALLEL_EPSILON) {
        const tA = wx * dx + wy * dy;
        const tB = tA + ex * dx + ey * dy;
        for (const t of [tA, tB]) {
          if (t > RAY_SELF_INTERSECTION_EPSILON_MM && t < best) {
            best = t;
          }
        }
      }
      continue;
    }
    const t = cross2d(wx, wy, ex, ey) / denom;
    const u = cross2d(wx, wy, dx, dy) / denom;
    if (t > RAY_SELF_INTERSECTION_EPSILON_MM && u >= -1e-9 && u <= 1 + 1e-9) {
      if (t < best) {
        best = t;
      }
    }
  }
  return best === Infinity ? null : best;
}
