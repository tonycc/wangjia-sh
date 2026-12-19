import { isOpenShower } from "./shower";
import { doorDirections } from "./door-directions";
import { windowRecessPairs, RECESS_TYPE, ENCLOSED_TYPE, enclosedRecessPairs } from "./window-recess";
import { diningSeats } from "./dining";
import { floorMaterialOf } from "./materials";
import { presetColor } from "./presets";
import type { Document, Opening, Room } from "./model";
import { floors, collinearOpenings } from "./topology";
import { add, sub, mul, normal, unit, contains, box, polygon, difference, distance, intersection, wallPolygon, type MultiPolygon } from "./geometry";
export interface Surface {
  opacity?:number;
  materialId?:string;
  id: string;
  polygon: MultiPolygon;
  bottom: number;
  top: number;
  color: number;
}
export interface Region {
  id: string;
  polygon: MultiPolygon;
  room: Room;
  parentRoomId?: string;
}
// 只有通过同源导入分类、并仍满足围合规则的附属小区域才隐藏，不能只看面积。
export function isConcealedRegion(r: Region): boolean {
  return r.room.type === ENCLOSED_TYPE && !!r.parentRoomId;
}
export function regions(document: Document): Region[] {
  const result: Region[] = floors(document).map((p, i) => {
    const matched = Object.entries(document.rooms).filter(([, r]) => contains(p, r.anchor)).sort(([a], [b]) => a.localeCompare(b));
    const [id, room] = matched[0] ?? [`unassigned-${i}`, { type: "unknown", name: "未识别房间", floorMaterialId: "floor-wood-1", floorElevation: 0, ceilingHeight: 2800, anchor: { x: 0, y: 0 } }];
    return { id, room, polygon: p };
  });
  if (result.some(r => r.room.type === RECESS_TYPE)) {
    for (const [child, parent] of windowRecessPairs(document, result.map(r => r.polygon), result.map(r => r.room.floorElevation)))
      if (result[child].room.type === RECESS_TYPE && result[parent].room.type !== RECESS_TYPE) result[child].parentRoomId = result[parent].id;
  }
  for (const [child, parent] of enclosedRecessPairs(document, result.map(r => r.polygon)))
    if (result[child].room.type === ENCLOSED_TYPE && result[parent].room.type !== ENCLOSED_TYPE) result[child].parentRoomId = result[parent].id;
  return result;
}
/** 墙体两端各延长半个墙厚以填满转角；斜接时延长部分会伸进相邻墙的门窗，需为其让出位置。墙体本身不裁。 */
function capOpenings(d: Document, wallId: string, own: [string, Opening][]): { polygon: MultiPolygon; bottom: number; top: number }[] {
  const w = d.walls[wallId], a = d.nodes[w.a], b = d.nodes[w.b], skip = new Set(own.map(([id]) => id));
  return Object.entries(d.openings).flatMap(([id, o]) => {
    const host = d.walls[o.wallId];
    if (skip.has(id) || !host) return [];
    const start = d.nodes[host.a], u = unit(sub(d.nodes[host.b], start)), center = add(start, mul(u, o.offset));
    if (Math.min(distance(a, center), distance(b, center)) > o.width / 2 + host.thickness + w.thickness) return [];
    const bottom = host.bottom + Math.max(0, o.sill), top = Math.min(host.top, host.bottom + o.head);
    if (top <= w.bottom || bottom >= w.top) return [];
    const body = wallPolygon(a, b, w.thickness, false), caps = difference(wallPolygon(a, b, w.thickness), body);
    // 延长部分可能探出门窗所在墙的表面，前后各放宽一个墙厚。
    const opening = wallPolygon(add(center, mul(u, -o.width / 2)), add(center, mul(u, o.width / 2)), host.thickness + w.thickness * 2, false);
    const polygon = intersection(caps, opening);
    return polygon.length ? [{ polygon, bottom, top }] : [];
  });
}
export interface Solid { polygon: MultiPolygon; bottom: number; top: number }
/** 实体墙按门窗高度分层后的形状，已扣除门窗。 */
export function wallLayers(d: Document, id: string): Solid[] {
  const w = d.walls[id];
  if (w.structure === "virtual") return [];
  const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a));
  const cutouts = collinearOpenings(d,id);
  const gaps = capOpenings(d, id, cutouts);
  const levels = [...new Set([w.bottom, w.top, ...cutouts.flatMap(([, o]) => [Math.max(w.bottom, w.bottom + o.sill), Math.min(w.top, w.bottom + o.head)]), ...gaps.flatMap(g => [g.bottom, g.top])])].filter(z => z >= w.bottom && z <= w.top).sort((a, b) => a - b);
  const whole = wallPolygon(a, d.nodes[w.b], w.thickness);
  return levels.slice(0, -1).map((bottom, i) => {
    const top = levels[i + 1];
    const holes = cutouts.filter(([, o]) => w.bottom + o.sill < top && w.bottom + o.head > bottom).map(([, o]) => wallPolygon(add(a, mul(u, o.offset - o.width / 2)), add(a, mul(u, o.offset + o.width / 2)), w.thickness + 2, false));
    holes.push(...gaps.filter(g => g.bottom < top && g.top > bottom).map(g => g.polygon));
    return { polygon: difference(whole, ...holes), bottom, top };
  });
}
/** 柱子和梁的形状；地面孔洞与标高不全的梁没有实体。 */
export function elementSolid(d: Document, id: string, rs: Region[]): Solid | null {
  const e = d.structuralElements[id];
  if (e.kind === "floor_hole" || e.kind === "beam" && (e.bottom == null || e.top == null)) return null;
  const r = rs.find(r => contains(r.polygon, e.polygon[0]))?.room;
  return { polygon: polygon(e.polygon), bottom: e.bottom ?? r?.floorElevation ?? 0, top: e.top ?? ((r?.floorElevation ?? 0) + (r?.ceilingHeight ?? 2800)) };
}
export function structuralSurfaces(d: Document, rs = regions(d)): Surface[] {
  const surfaces: Surface[] = [];
  const directions = doorDirections(d);
  for (const r of rs) {
    const floor = floorMaterialOf(r.room);
    surfaces.push({ id: r.id, materialId:isConcealedRegion(r) ? undefined : floor?.id, polygon: r.polygon, bottom: (r.room.floorElevation ?? 0) - 30, top: r.room.floorElevation ?? 0, color: isConcealedRegion(r) ? 0x656964 : floor?.color3d ?? 0xe3d9cb });
  }
  for (const [id, w] of Object.entries(d.walls)) {
    if (w.structure === "virtual") {
      const a=d.nodes[w.a],b=d.nodes[w.b],center=mul(add(a,b),0.5),n=normal(unit(sub(b,a)));
      const sides=[-1,1].map(side=>rs.find(r=>contains(r.polygon,add(center,mul(n,side*25)))));
      if(sides[0]&&sides[1]){
        const levels=sides.map(r=>r!.room.floorElevation??0);
        if(levels[0]!==levels[1])surfaces.push({id:`step-${id}`,polygon:wallPolygon(a,b,1,false),bottom:Math.min(...levels),top:Math.max(...levels),color:0xbcb9ae});
      }
      continue;
    }
    const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a));
    const openings = Object.entries(d.openings).filter(([, o]) => o.wallId === id);
    wallLayers(d, id).forEach((layer, i) => surfaces.push({ id: `${id}-${i}`, ...layer, color: 0xecece6 }));
    for (const [oid, o] of openings) {
      const center = add(a, mul(u, o.offset)), v = normal(u);
      const neighbors = [-1, 1].map(side => rs.find(r => contains(r.polygon, add(center, mul(v, side * (w.thickness / 2 + 25)))))).filter((r): r is Region => !!r);
      if (!neighbors.length)
        continue;
      const elevations = neighbors.map(r => r.room.floorElevation ?? 0), level = Math.max(...elevations);
      if (w.bottom + o.sill <= level + 20)
        surfaces.push({ id: `threshold-${oid}`,
          polygon: wallPolygon(add(center, mul(u, -o.width / 2)), add(center, mul(u, o.width / 2)), w.thickness, false),
          bottom: Math.min(...elevations) - 30, top: level, color: 0xbcb9ae });
      if(o.kind==="window")surfaces.push({id:`glass-${oid}`,polygon:wallPolygon(add(center,mul(u,-o.width/2)),add(center,mul(u,o.width/2)),3,false),bottom:w.bottom+o.sill,top:w.bottom+o.head,color:0xabc5cf,opacity:0.25});
      const swing = directions.get(oid)?.swing;
      if(swing) surfaces.push({id:`leaf-${oid}`,polygon:swing.leaf,bottom:w.bottom+o.sill,top:w.bottom+o.head-30,color:0xc1b09a});
      // 简化门窗框，所有尺寸与同一洞口一致。
      const lo = w.bottom + o.sill, hi = w.bottom + o.head;
      for (const side of [-1, 1])
        surfaces.push({ id: `frame-${oid}-${side}`,
          polygon: wallPolygon(add(center, mul(u, side * (o.width / 2 - 20) - 20)), add(center, mul(u, side * (o.width / 2 - 20) + 20)), w.thickness, false), bottom: lo, top: hi, color: 0xb9beb9 });
    }
  }
  for (const id of Object.keys(d.structuralElements)) {
    const solid = elementSolid(d, id, rs);
    if (solid) surfaces.push({ id, ...solid, color: 0xd7d9d3 });
  }
  return surfaces;
}
export function furnitureSurfaces(d: Document, rs = regions(d)): Surface[] {
  return Object.entries(d.furniture).flatMap(([id, f]) => {
    const z = (rs.find(r => contains(r.polygon, { x: f.x, y: f.y }))?.room.floorElevation ?? 0) + (f.elevation ?? 0);
    const make = (suffix: string, x: number, y: number, w: number, depth: number, bottom: number, top: number, color: number): Surface => {
      const rad = f.rotation * Math.PI / 180;
      // 局部位移必须先乘各自轴的真实尺寸，再旋转。
      const cx = f.x + x * f.width * Math.cos(rad) - y * f.depth * Math.sin(rad), cy = f.y + x * f.width * Math.sin(rad) + y * f.depth * Math.cos(rad);
      return { id: `${id}-${suffix}`, polygon: box(cx, cy, w * f.width, depth * f.depth, f.rotation), bottom: z + bottom * f.height, top: z + top * f.height, color: f.presetId === `${f.categoryId}-2` ? presetColor(f.categoryId, f.presetId) ?? color : color };
    };
    if (f.categoryId === "dining-set")
      return [make("table", 0, 0, 1, .44, .83, .9, 0xbbaa90), ...(diningSeats(f)===2?[0]:diningSeats(f)===6?[-.33,0,.33]:[-.26,.26]).flatMap(x => [-1, 1].flatMap(side => [
        make(`chair-${x}-${side}`, x, side * .35, Math.min(.5,450/f.width), .27, 0, .55, 0xcad1c8),
        make(`back-${x}-${side}`, x, side * .47, Math.min(.5,450/f.width), .06, .55, 1, 0xb1bdb5),
      ]))];
    if(f.categoryId==="rug")return [make("rug",0,0,1,1,0,1,0xd9cfbf)];
    if(isOpenShower(f))return [make("wet-floor",0,0,1,1,0,2/f.height,0xdceaf4),make("drain",0,0,.08,.08,2/f.height,4/f.height,0x8d969b)];
    const alternate=f.presetId===`${f.categoryId}-2`;
    if (["bed", "kids-bed"].includes(f.categoryId))
      return [make("base", 0, 0, 1, 1, 0, 0.45, 0xcac1b5), make("mattress", 0, 0.03, 0.94, 0.94, 0.45, 0.7, 0xf2eee5), make("head", 0, alternate ? -.45 : -.47, 1, alternate ? .1 : .06, 0, 1, 0xb8ad9f)];
    if (f.categoryId === "sofa")
      return [make("base", 0, 0, 1, 1, 0, 0.55, 0xc3cdc7), make("back", 0, alternate ? -.39 : -.43, 1, alternate ? .22 : .14, 0, 1, 0xb1bdb5), make("left", -0.45, 0, 0.1, 1, 0, 0.8, 0xb1bdb5), make("right", 0.45, 0, 0.1, 1, 0, 0.8, 0xb1bdb5)];
    if (["dining-table", "coffee-table", "desk", "side-table", "dresser"].includes(f.categoryId))
      return [make("top", 0, 0, 1, 1, 0.92, 1, 0xbbaa90), ...[-0.4, 0.4].flatMap(x => [-0.4, 0.4].map(y => make(`leg-${x}-${y}`, x, y, 0.06, 0.06, 0, 0.92, 0x8d8070)))];
    const body=make("body",0,0,1,1,0,1,0xcad1c8);
    return alternate ? [body,make("front",0,.49,.9,.02,.15,.85,0xa88e73)] : [body];
  });
}
