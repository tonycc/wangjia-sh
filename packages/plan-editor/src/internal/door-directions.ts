// 开门方向仅由结构和用途派生；推定结果不写回来源字段，也不随家具移动而改变。
import type { Document, Opening, Point } from "./model";
import { floors, collinearOpenings } from "./topology";
import { add, sub, mul, unit, normal, segmentDistance, contains, bounds, area, polygon, wallPolygon, union, difference, type MultiPolygon, overlapArea, outsideArea } from "./geometry";
export interface DoorSwing {
  hinge: Point; tip: Point; closed: Point; radius: number; start: number; end: number; anticlockwise: boolean;
  sector: MultiPolygon; leaf: MultiPolygon; clearance: MultiPolygon[];
}
export interface DoorDirection {
  opening: Opening;
  source: "provided" | "inferred" | "unknown";
  swing?: DoorSwing;
}
export function doorSwing(d: Document, o: Opening): DoorSwing | undefined {
  if (o.kind !== "swing_door" || !o.hinge || !o.swingSide) return;
  const w = d.walls[o.wallId], u = unit(sub(d.nodes[w.b], d.nodes[w.a])), v = normal(u);
  const center = add(d.nodes[w.a], mul(u, o.offset));
  // 开口宽度是毛洞跨度，示意门扇留两侧各 20mm 的门框安装余量。
  const inset = Math.min(20, o.width / 4), radius = o.width - 2 * inset;
  const hinge = add(center, mul(u, (o.hinge === "end" ? 1 : -1) * (o.width / 2 - inset)));
  const along = mul(u, o.hinge === "end" ? -1 : 1), side = o.swingSide === "right" ? -1 : 1;
  const closed = add(hinge, mul(along, radius)), tip = add(hinge, mul(v, side * radius));
  const start = Math.atan2(along.y, along.x), turn = (o.hinge === "end" ? -side : side) * Math.PI / 2;
  // 用外接弦而非内接弦包络扇形，家具不能落进弧线与折线之间的误差带。
  const steps = Math.min(128, Math.max(16, Math.ceil(Math.PI / 2 / (2 * Math.acos(Math.max(-1, 1 - 1 / radius))))));
  const points = [hinge, closed];
  for (let i = 0; i < steps; i++) {
    const angle = start + turn * (i + .5) / steps, outer = radius / Math.cos(turn / steps / 2);
    points.push(add(hinge, { x: Math.cos(angle) * outer, y: Math.sin(angle) * outer }));
  }
  points.push(tip);
  const sector = polygon(points), leaf = wallPolygon(hinge, tip, 30, false);
  return { hinge, tip, closed, radius, start, end: start + turn, anticlockwise: turn < 0,
    sector, leaf, clearance: [sector, leaf] };
}
const cache = new WeakMap<Document["openings"], { nodes: Document["nodes"]; walls: Document["walls"]; rooms: Document["rooms"];
  elements: Document["structuralElements"]; result: Map<string, DoorDirection> }>();
const priority = (type: string) => ["bedroom", "bathroom", "kitchen", "study"].includes(type) ? 3
  : ["living", "living_dining", "dining", "hallway"].includes(type) ? 2 : type === "balcony" ? 1 : 0;
export function doorDirections(d: Document): Map<string, DoorDirection> {
  const previous = cache.get(d.openings);
  if (previous && previous.nodes === d.nodes && previous.walls === d.walls && previous.rooms === d.rooms && previous.elements === d.structuralElements) return previous.result;
  const result = new Map<string, DoorDirection>();
  const extents = new WeakMap<MultiPolygon, ReturnType<typeof bounds>>();
  const extent = (shape: MultiPolygon) => {
    let value = extents.get(shape); if (!value) { value = bounds(shape); extents.set(shape, value); } return value;
  };
  const overlaps = (a: MultiPolygon, b: MultiPolygon) => {
    const x = extent(a), y = extent(b);
    return !(x.maxX <= y.minX || y.maxX <= x.minX || x.maxY <= y.minY || y.maxY <= x.minY)
      && overlapArea(a, b) > 1;
  };
  const doors = Object.entries(d.openings).filter(([, o]) => o.kind === "swing_door");
  // 与房间投影一致地匹配锚点，不依赖投影模块，避免 2D/3D 的循环依赖。
  const rs = floors(d).map(p => ({ polygon: p, size: area(p), room: Object.entries(d.rooms)
    .filter(([, r]) => contains(p, r.anchor)).sort(([a], [b]) => a.localeCompare(b))[0]?.[1] }));
  const wallBodies = Object.entries(d.walls).filter(([, w]) => w.structure !== "virtual").map(([id, w]) => {
    const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a));
    const holes = collinearOpenings(d,id).filter(([,o])=>o.kind!=="window").map(([,o])=>
      wallPolygon(add(a,mul(u,o.offset-o.width/2)),add(a,mul(u,o.offset+o.width/2)),w.thickness+2,false));
    return { id, w, shape: difference(wallPolygon(a, d.nodes[w.b], w.thickness), ...holes) };
  });
  const accepted: DoorSwing[] = [];
  type Candidate = { opening: Opening; swing: DoorSwing; sideRank: number; wallDistance: number };
  const pending: { id: string; o: Opening; center: Point; candidates: Candidate[] }[] = [];
  for (const [id, o] of doors) {
    const known = doorSwing(d, o);
    if (known) { result.set(id, { opening: o, source: "provided", swing: known }); accepted.push(known); continue; }
    const w = d.walls[o.wallId], a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a)), v = normal(u), center = add(a, mul(u, o.offset));
    const sides = (["left", "right"] as const).map(side => {
      const sign = side === "left" ? 1 : -1;
      const point = add(center, mul(v, sign * (w.thickness / 2 + 25)));
      return { side, region: rs.find(r => contains(r.polygon, point)) };
    }).filter(s => !!s.region).sort((a, b) => priority(b.region!.room?.type ?? "unknown") - priority(a.region!.room?.type ?? "unknown")
      || a.region!.size - b.region!.size
      || (a.region!.room?.anchor.x ?? 0) - (b.region!.room?.anchor.x ?? 0)
      || (a.region!.room?.anchor.y ?? 0) - (b.region!.room?.anchor.y ?? 0));
    const portal = wallPolygon(add(center, mul(u, -o.width / 2)), add(center, mul(u, o.width / 2)), w.thickness + 2, false);
    const candidates: Candidate[] = [];
    for (const [sideRank, side] of sides.entries()) {
      if (o.swingSide && o.swingSide !== side.side) continue;
      const available = union(side.region!.polygon, portal);
      // 门扇铰链允许贴合自身门框，其他墙柱仍按完整 30mm 厚门扇检查。
      const leafPortal = wallPolygon(add(center, mul(u, -o.width / 2 - 16)), add(center, mul(u, o.width / 2 + 16)), w.thickness + 2, false);
      const leafAvailable = union(side.region!.polygon, leafPortal);
      for (const hinge of ["start", "end"] as const) {
        if (o.hinge && o.hinge !== hinge) continue;
        const opening = { ...o, hinge, swingSide: side.side }, swing = doorSwing(d, opening)!;
        if (outsideArea(swing.sector, available) > 1
          || outsideArea(swing.leaf, leafAvailable) > 1
          || wallBodies.some(wall => (wall.id === o.wallId ? [swing.sector] : swing.clearance).some(shape => overlaps(shape, wall.shape)))
          || Object.values(d.structuralElements).some(e => (e.kind !== "beam" || e.bottom != null && e.top != null && e.bottom < w.bottom + o.head && e.top > w.bottom + o.sill)
            && swing.clearance.some(shape => overlaps(shape, polygon(e.polygon))))) continue;
        const midpoint = mul(add(swing.hinge, swing.tip), .5);
        const wallDistance = Math.min(1e9, ...wallBodies.filter(wall => wall.id !== o.wallId).map(wall =>
          segmentDistance(midpoint, d.nodes[wall.w.a], d.nodes[wall.w.b]) - wall.w.thickness / 2));
        candidates.push({ opening, swing, sideRank, wallDistance });
      }
    }
    candidates.sort((a, b) => a.sideRank - b.sideRank || a.wallDistance - b.wallDistance
      || a.swing.hinge.x - b.swing.hinge.x || a.swing.hinge.y - b.swing.hinge.y);
    pending.push({ id, o, center, candidates });
  }
  // 先确定选择较少的门，再处理其余门；按几何位置排序，不让墙线端点顺序决定结果。
  pending.sort((a, b) => a.candidates.length - b.candidates.length || a.center.x - b.center.x || a.center.y - b.center.y || a.id.localeCompare(b.id));
  for (const { id, o, candidates } of pending) {
    const choice = candidates.find(c => accepted.every(other => c.swing.clearance.every(shape => other.clearance.every(blocked => !overlaps(shape, blocked)))));
    if (choice) { accepted.push(choice.swing); result.set(id, { opening: choice.opening, source: "inferred", swing: choice.swing }); }
    else result.set(id, { opening: o, source: "unknown" });
  }
  cache.set(d.openings, { nodes: d.nodes, walls: d.walls, rooms: d.rooms, elements: d.structuralElements, result });
  return result;
}
export function doorDirectionNotes(d: Document): string[] {
  const values = [...doorDirections(d).values()], unknown = values.filter(v => v.source === "unknown").length;
  return [...(values.some(v => v.source === "inferred") ? ["部分门按空间推定开启方向，请以实际户型为准"] : []),
    ...(unknown ? [`${unknown} 处门的开启方向无法确定，暂以门洞表示`] : [])];
}
