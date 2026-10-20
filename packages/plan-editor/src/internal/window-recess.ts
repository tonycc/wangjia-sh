// 附属飘窗必须由浅凹口、L/U 形窗与通向主房间的低墙共同证明，不能只按面积识别。
import type { Document } from "./model";
import { add, sub, mul, dot, unit, normal, contains, area, type MultiPolygon } from "./geometry";
export const RECESS_TYPE = "window_recess";
export const RECESS_NOTE = "附属飘窗区域，默认留空";
export function windowRecessPairs(d: Document, polygons: MultiPolygon[], levels: number[], allowCorner = true): Map<number, number> {
  const result = new Map<number, number>(), sizes = polygons.map(area);
  const locate = (p: { x: number; y: number }) => polygons.findIndex(r => contains(r, p));
  for (const wall of Object.values(d.walls)) {
    if (wall.structure === "virtual" || wall.top - wall.bottom > 1020) continue;
    const a = d.nodes[wall.a], u = unit(sub(d.nodes[wall.b], a)), n = normal(u), mid = mul(add(a, d.nodes[wall.b]), .5);
    const sides = [-1, 1].map(side => locate(add(mid, mul(n, side * (wall.thickness / 2 + 25)))));
    if (sides.some(i => i < 0) || sides[0] === sides[1]) continue;
    const child = sizes[sides[0]] < sizes[sides[1]] ? sides[0] : sides[1], parent = sides.find(i => i !== child)!;
    const level = levels[child];
    if (level !== levels[parent] || wall.bottom > level + 20 || wall.top < level + 150 || wall.top > level + 900
      || sizes[child] > 2_500_000 || sizes[parent] < 4 * sizes[child]) continue;
    const v = mul(n, child === sides[0] ? -1 : 1);
    const points = polygons[child].flatMap(rings => rings[0].map(([x, y]) => ({ x: dot(sub({ x, y }, a), u), y: dot(sub({ x, y }, a), v) })));
    const minX = Math.min(...points.map(p => p.x)), maxX = Math.max(...points.map(p => p.x));
    const minY = Math.min(...points.map(p => p.y)), maxY = Math.max(...points.map(p => p.y));
    const width = maxX - minX, depth = maxY - minY;
    if (width < 400 || width > 4000 || depth < 150 || depth > 1000 || sizes[child] < .9 * width * depth) continue;
    const windows = new Set<string>();
    let hasDoor = false;
    for (const opening of Object.values(d.openings)) {
      const host = d.walls[opening.wallId];
      if (host.structure === "virtual") continue;
      const h = d.nodes[host.a], axis = unit(sub(d.nodes[host.b], h)), inward = normal(axis);
      const center = add(h, mul(axis, opening.offset));
      const adjacent = [-.25, 0, .25].some(t => [-1, 1].some(side => contains(polygons[child],
        add(add(center, mul(axis, t * opening.width)), mul(inward, side * (host.thickness / 2 + 25))))));
      if (!adjacent) continue;
      if (opening.kind !== "window") { hasDoor = true; continue; }
      if (host.bottom + opening.sill < level + 100 || host.bottom + opening.sill > level + 1200 || opening.width < 200) continue;
      const x = dot(sub(center, a), u), y = dot(sub(center, a), v), parallel = Math.abs(dot(axis, u));
      const tolerance = host.thickness / 2 + 50;
      if (parallel > .95 && Math.abs(y - maxY) <= tolerance) windows.add("back");
      if (parallel < .1 && Math.abs(x - minX) <= tolerance) windows.add("left");
      if (parallel < .1 && Math.abs(x - maxX) <= tolerance) windows.add("right");
    }
    if (!hasDoor && (windows.size === 3 || allowCorner && windows.has("back") && (windows.has("left") || windows.has("right")))) result.set(child, parent);
  }
  return result;
}

// 同源小型无门围合只作附属凹位，不能凭薄墙分割结果复制卧室或卫生间用途。
export const ENCLOSED_TYPE = "enclosed_recess";
export function enclosedRecessPairs(d: Document, polygons: MultiPolygon[]): Map<number, number> {
  const result = new Map<number, number>(), sizes = polygons.map(area);
  if (!sizes.some(size => size > 0 && size <= 500000)) return result;
  const locate = (p: {x:number;y:number}) => polygons.findIndex(r => contains(r,p));
  const accessible = new Set<number>();
  for (const o of Object.values(d.openings)) {
    const w=d.walls[o.wallId],a=d.nodes[w.a],u=unit(sub(d.nodes[w.b],a)),n=normal(u),center=add(a,mul(u,o.offset));
    for(const side of [-1,1]) accessible.add(locate(add(center,mul(n,side*(w.thickness/2+25)))));
  }
  for(const w of Object.values(d.walls)) {
    if(w.structure === "virtual" || w.thickness>100)continue;
    const a=d.nodes[w.a],b=d.nodes[w.b],n=normal(unit(sub(b,a))),mid=mul(add(a,b),.5);
    const sides=[-1,1].map(side=>locate(add(mid,mul(n,side*(w.thickness/2+25)))));
    if(sides.some(i=>i<0)||sides[0]===sides[1])continue;
    const child=sizes[sides[0]]<sizes[sides[1]]?sides[0]:sides[1],parent=sides.find(i=>i!==child)!;
    if(sizes[child]<=500000 && sizes[parent]>4*sizes[child] && !accessible.has(child))result.set(child,parent);
  }
  return result;
}
