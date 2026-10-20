// 通行关系是派生结果；不向文档写入虚拟家具、房间 ID 或推测的入户门标记。
import type { Document, Point } from "./model";
import type { Region } from "./projection";
import { millimeterPrecision, add, sub, mul, unit, normal, distance, contains, union, box, difference, intersection, wallPolygon, segmentDistance, dot, cross, polygon as makePolygon, lerp, type MultiPolygon, outsideArea } from "./geometry";
export interface DoorSide { roomId: string; point: Point }
export interface PassageDoor { id: string; width: number; center: Point; sides: DoorSide[]; approach?: MultiPolygon }
export interface OpenPortal { id: string; rooms: string[]; center?: Point; zone?: MultiPolygon; candidates: Point[] }
export interface PassageGroup { id: string; rooms: Region[]; polygon: MultiPolygon; accessPolygon?: MultiPolygon; targets: Point[]; doors: PassageDoor[]; portals: OpenPortal[]; structuralReasons: string[] }
export interface PassageTopology { groups: PassageGroup[]; byRoom: Map<string, PassageGroup>; doors: PassageDoor[]; reserved: MultiPolygon[]; entry?: PassageDoor; entryReason: string; notes: string[] }
// 门槛石、下沉卫生间等常见高差不超过一级台阶时仍按入口处理，另给提示；超过则视为不可通行。
export const THRESHOLD_TOLERANCE = 200;
// 门的归属按私密程度判断：窄门只影响更私密一侧的房间，公共区域不因卫生间、阳台的常规窄门被标红。
const privacy = (type: string) => ["bathroom", "balcony"].includes(type) ? 2 : ["bedroom", "study", "kitchen"].includes(type) ? 1 : 0;
export function passageTopology(d: Document, rs: Region[]): PassageTopology {
  // 窗台凹口不是需要步入的独立房间，也不制造跨低墙的通行口。
  const attachments = rs.filter(r => r.parentRoomId);
  rs = rs.filter(r => !r.parentRoomId);
  const locate = (p: Point) => rs.find(r => contains(r.polygon, p));
  const doors: PassageDoor[] = [], notes: string[] = [];
  // 家具归属与放置仍用房间地面；只为通路网格补门洞附近的可行走范围。
  const ground=rs.length?union(rs[0].polygon,...rs.slice(1).map(r=>r.polygon)):[];
  for (const [id, o] of Object.entries(d.openings)) {
    const w = d.walls[o.wallId];
    if (o.kind === "window" || w.structure === "virtual") continue;
    const a = d.nodes[w.a], u = unit(sub(d.nodes[w.b], a)), n = normal(u), center = add(a, mul(u, o.offset));
    const sides: DoorSide[] = [];
    for (const side of [-1, 1]) {
      const room = locate(add(center, mul(n, side * (w.thickness / 2 + 25))));
      const step = room ? millimeterPrecision(w.bottom + o.sill - (room.room.floorElevation ?? 0)) : Infinity;
      if (room && step <= THRESHOLD_TOLERANCE) {
        sides.push({ roomId: room.id, point: add(center, mul(n, side * (w.thickness / 2 + 450))) });
        if (step > 20) notes.push(`${room.room.name}：门洞下沿高出地面 ${Math.round(step)} mm，已按可通行入口处理，请确认`);
      }
    }
    const angle=Math.atan2(u.y,u.x)*180/Math.PI;
    const bridge=box(center.x,center.y,o.width,w.thickness+2,angle);
    const corridor=box(center.x,center.y,o.width,w.thickness+2000,angle);
    const exterior=sides.length===1?[-1,1].filter(side=>!locate(add(center,mul(n,side*(w.thickness/2+25))))).map(side=>{const p=add(center,mul(n,side*(w.thickness/2+500)));return box(p.x,p.y,o.width,1000,angle);}):[];
    // 仅补实际门洞及门外已有地面；柱、洞和其他墙仍是障碍。
    const obstacles=[...Object.entries(d.walls).filter(([wallId,wall])=>wallId!==o.wallId&&wall.structure!=="virtual")
      .map(([,wall])=>{
        const a=d.nodes[wall.a],b=d.nodes[wall.b],shape=wallPolygon(a,b,wall.thickness);
        return Math.abs(dot(u,unit(sub(b,a))))>.999999 && Math.abs(cross(sub(a,center),u))<=1 ? difference(shape,bridge) : shape;
      }),
      ...Object.values(d.structuralElements).filter(e=>e.kind!=="beam").map(e=>makePolygon(e.polygon))];
    const approach=difference(intersection(corridor,union(ground,bridge,...exterior)),...obstacles);
    for(const side of sides){
      const floor=union(rs.find(r=>r.id===side.roomId)!.polygon,approach);
      const fits=(p:Point)=>contains(floor,p)&&floor.every(rings=>rings.every(ring=>ring.every(([x,y],i)=>{
        const next=ring[(i+1)%ring.length];return segmentDistance(p,{x,y},{x:next[0],y:next[1]})>=250;
      })));
      // 浅门厅里 450 mm 固定目标可能贴到背墙。只在原点无净空时，沿同一门法线退到仍可容纳 500 mm 通路的点。
      if(!fits(side.point)){
        const direction=unit(sub(side.point,center));
        const fallback=[350,250,150,25].map(depth=>add(center,mul(direction,w.thickness/2+depth))).find(fits);
        if(fallback)side.point=fallback;
      }
    }
    doors.push({ id, width: o.width, center, sides, approach });
  }
  const parent = new Map(rs.map(r => [r.id, r.id]));
  const find = (id: string): string => { const p = parent.get(id)!; return p === id ? id : find(p); };
  const links: { id: string; rooms: string[]; a: Point; b: Point }[] = [];
  for (const [id, w] of Object.entries(d.walls)) {
    if (w.structure !== "virtual") continue;
    const a = d.nodes[w.a], b = d.nodes[w.b], n = normal(unit(sub(b, a)));
    const pairs = new Map<string, string[]>();
    for (const t of [.25, .5, .75]) {
      const p = lerp(a, b, t), rooms = [-1, 1].map(side => locate(add(p, mul(n, side * 25)))?.id).filter((v): v is string => !!v);
      if (rooms.length && new Set(rooms).size === rooms.length) pairs.set([...rooms].sort().join("|"), rooms);
    }
    const adjacentPairs = [...pairs.values()], validPairs = adjacentPairs.filter(rooms => rooms.length === 2);
    for (const rooms of validPairs.length ? validPairs : adjacentPairs) {
      if (rooms.length === 2) parent.set(find(rooms[1]), find(rooms[0]));
      links.push({ id, rooms, a, b });
    }
  }
  const buckets = new Map<string, Region[]>();
  for (const r of rs) { const key = find(r.id); buckets.set(key, [...buckets.get(key) ?? [], r]); }
  const groups: PassageGroup[] = [], reserved: MultiPolygon[] = [], byRoom = new Map<string, PassageGroup>();
  for (const [id, rooms] of buckets) {
    const ids = new Set(rooms.map(r => r.id)), polygon = union(rooms[0].polygon, ...rooms.slice(1).map(r => r.polygon));
    const groupDoors = doors.filter(door => door.sides.some(s => ids.has(s.roomId)));
    const targets = groupDoors.flatMap(door => door.sides.filter(s => ids.has(s.roomId)).map(s => s.point));
    const structuralReasons: string[] = [], portals: OpenPortal[] = [];
    for (const link of links.filter(l => l.rooms.some(id => ids.has(id)))) {
      const portal: OpenPortal = { id: link.id, rooms: link.rooms, candidates: [] }, len = distance(link.a, link.b), u = unit(sub(link.b, link.a));
      if (link.rooms.length !== 2) structuralReasons.push("虚拟分区未连接两个有效房间，请检查户型结构");
      else if (millimeterPrecision(len) >= 800) {
        const candidates = Array.from({ length: 9 }, (_, i) => lerp(link.a, link.b, (400 + (len - 800) * i / 8) / len))
          .sort((a, b) => targets.reduce((s, p) => s + distance(p, a), 0) - targets.reduce((s, p) => s + distance(p, b), 0));
        for (const p of candidates) {
          const zone = box(p.x, p.y, 800, 1000, Math.atan2(u.y, u.x) * 180 / Math.PI);
          if (outsideArea(zone, polygon) > 1) continue;
          // 通行口必须确实跨越对应两区，不利用旁边第三个房间兜底。
          const n = normal(u), adjacent = [-1, 1].map(side => locate(add(p, mul(n, side * 25)))?.id);
          if (!link.rooms.every(id => adjacent.includes(id))) continue;
          portal.candidates.push(p);
          if (!portal.center) { portal.center = p; portal.zone = zone; reserved.push(zone); }
        }
      }
      if (link.rooms.length === 2 && !portal.center) structuralReasons.push("开放分区之间没有可用的 800 mm 通行口");
      portals.push(portal);
    }
    if (!groupDoors.length) structuralReasons.push("未识别可验证的房间入口");
    const rank = (roomId: string) => privacy(rs.find(r => r.id === roomId)!.room.type);
    const owns = (door: PassageDoor) => Math.max(...door.sides.filter(s => ids.has(s.roomId)).map(s => rank(s.roomId))) >= Math.max(...door.sides.map(s => rank(s.roomId)));
    if (groupDoors.length > 1 && groupDoors.some(door => millimeterPrecision(door.width) < 800 && owns(door))) structuralReasons.push("原有门洞净宽不足 800 mm，需核对结构尺寸");
    targets.push(...portals.flatMap(p => p.candidates));
    const accessPolygon=union(polygon,...groupDoors.map(door=>door.approach!));
    const group = { id, rooms, polygon, accessPolygon, targets, doors: groupDoors, portals, structuralReasons: [...new Set(structuralReasons)] };
    groups.push(group); rooms.forEach(r => byRoom.set(r.id, group));
  }
  for (const r of attachments) { const group = byRoom.get(r.parentRoomId!); if (group) byRoom.set(r.id, group); }
  const living = new Set(rs.filter(r => ["living", "living_dining", "hallway"].includes(r.room.type)).map(r => r.id));
  const exterior = doors.filter(door => door.sides.length === 1);
  const entry = exterior.find(door => living.has(door.sides[0].roomId)) ?? exterior[0]
    ?? doors.find(door => door.sides.some(s => living.has(s.roomId)));
  return { groups, byRoom, doors, reserved, notes: [...new Set(notes)], entry, entryReason: !entry ? "未识别入户门，请确认户型入口"
    : exterior.includes(entry) ? "入户门按外墙洞口推定，请确认" : "未识别外墙入户门，暂以客厅门为起点，请确认" };
}
