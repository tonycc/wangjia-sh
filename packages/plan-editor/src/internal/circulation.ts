import { isOpenShower } from "./shower";
import { clearsFloor } from "./floor-items";
import type { Document, Furniture } from "./model";
import { regions, type Region } from "./projection";
import { catalog } from "./layout-candidates";
import { accessZones, isBed, clearUsageAlternatives, footprint, doorZoneGroups } from "./layout-space";
import { millimeterPrecision, contains, overlapArea } from "./geometry";
import { passageTopology, type PassageGroup, type PassageTopology } from "./circulation-topology";
import { passageGrid } from "./passage-grid";
export interface CirculationResult { passed: boolean; layoutPassed: boolean; passagePassed: boolean; reasons: string[]; structuralReasons: string[]; cells: number }
export function groupCirculation(group: PassageGroup) {
  const floor = group.accessPolygon ?? group.polygon, grid = passageGrid(floor, group.targets);
  // 格心与走廊中线的偏差最多半格；判为不通时依次换用 x、y 方向平移半格的网格重试，
  // 任一网格找到精确净空的连续路径即为可通行。仍按精确半径判断，不会放行更窄的通道。
  // 平移网格按需逐个建立：前一个已连通就不再建后面的网格。
  const shifts = [
    { x: .5, y: 0 }, { x: 0, y: .5 }, { x: .5, y: .5 },
    { x: -.25, y: -.25 }, { x: .25, y: .25 },
  ], shifted: ReturnType<typeof passageGrid>[] = [];
  function* alternates() { for (let i = 0; i < shifts.length; i++) { if (!shifted[i]) shifted[i] = passageGrid(floor, group.targets, shifts[i]); yield shifted[i]; } }
  // 房门之间的连续通道：卧室内（如卧室门到阳台门、主卫门）按床尾通道 600 mm（2026-10-11 确认），其余空间 800 mm。
  // 卧室按 550 mm 扫掠圆判定：格心连同半格平移网格间距 50 mm，净宽不小于 600 mm 的通道必然有格心落入合法带。
  const bedroomOnly = group.rooms.every(r => r.room.type === "bedroom"), passageRadius = bedroomOnly ? 275 : 400, passageWidth = bedroomOnly ? 600 : 800;
  const doorCount = group.targets.length - group.portals.reduce((s, p) => s + p.candidates.length, 0);
  let offset = doorCount;
  const portalTargets = group.portals.map(p => { const indices = p.candidates.map((_, i) => offset + i); offset += indices.length; return indices; });
  const connected = (r: ReturnType<ReturnType<typeof grid.evaluate>["flood"]>) => doorCount > 0
    && r.indices.slice(0, doorCount).every(i => i >= 0 && r.seen[i])
    && portalTargets.filter(indices => indices.length).every(indices => indices.some(k => r.indices[k] >= 0 && r.seen[r.indices[k]]));
  const compute = (furniture: Furniture[]): CirculationResult => {
    const state = grid.evaluate(furniture), reasons: string[] = [];
    let access = state.flood(250), accessGrid = grid;
    if (!connected(access)) for (const g of alternates()) { const r = g.evaluate(furniture).flood(250); if (connected(r)) { access = r; accessGrid = g; break; } }
    let passage = group.targets.length > 1 ? state.flood(passageRadius) : access;
    if (group.targets.length > 1 && !connected(passage)) for (const g of alternates()) { const r = g.evaluate(furniture).flood(passageRadius); if (connected(r)) { passage = r; break; } }
    if (!connected(passage) && group.targets.length > 1) reasons.push(`房门或开放分区之间未找到连续 ${passageWidth} mm 通道`);
    if (group.targets.length && !connected(access)) reasons.push("入口或房内通路受阻");
    const reaches = (g: ReturnType<typeof passageGrid>, seen: Uint8Array, f: Furniture) =>
      (isBed(f) ? clearUsageAlternatives(f, group.polygon, furniture.filter(o => o !== f)) : [accessZones(f, furniture)])
        .some(zones => zones.every(zone => g.reaches(seen, zone)));
    let altIndex = 0;
    const altAccess: { grid: ReturnType<typeof passageGrid>; seen: Uint8Array }[] = [];
    const reachable = (f: Furniture) => {
      if (reaches(accessGrid, access.seen, f)) return true;
      if (!connected(access)) return false;
      if (altAccess.some(a => reaches(a.grid, a.seen, f))) return true;
      while (altIndex < shifts.length) {
        const i = altIndex++;
        if (!shifted[i]) shifted[i] = passageGrid(floor, group.targets, shifts[i]);
        const g = shifted[i];
        if (g === accessGrid) continue;
        const r = g.evaluate(furniture).flood(250);
        if (!connected(r)) continue;
        altAccess.push({ grid: g, seen: r.seen });
        if (reaches(g, r.seen, f)) return true;
      }
      return false;
    };
    for (const f of furniture) if (!reachable(f))
      reasons.push(`${catalog.categories[f.categoryId]?.label ?? "家具"}的使用空间无法从入口到达`);
    return { passed: !reasons.length && !group.structuralReasons.length, layoutPassed: !reasons.length, passagePassed: connected(access) && portalTargets.every(indices => indices.length > 0),
      reasons: [...new Set([...group.structuralReasons, ...reasons])], structuralReasons: group.structuralReasons, cells: grid.count };
  };
  const cache=new Map<string,CirculationResult>(), signatures=new WeakMap<Furniture,string>();
  const evaluate=(items:Furniture[])=>{
    const key=items.map(f=>{let signature=signatures.get(f);if(!signature){signature=JSON.stringify([f.categoryId,f.presetId,f.x,f.y,f.width,f.depth,f.rotation]);signatures.set(f,signature);}return signature;}).sort().join("|");
    const cached=cache.get(key);if(cached)return cached;
    const result=compute(items);if(cache.size>=256)cache.delete(cache.keys().next().value!);cache.set(key,result);return result;
  };
  return { evaluate, reserve: () => grid.reserve([...Array.from({ length: doorCount }, (_, i) => i), ...portalTargets.flatMap(indices => indices.slice(0, 1))]) };
}
export function createCirculation(d: Document, r: Region): (furniture: Furniture[]) => CirculationResult {
  const topology = passageTopology(d, regions(d)), group = topology.byRoom.get(r.id)
    ?? { id: r.id, rooms: [r], polygon: r.polygon, targets: [], doors: [], portals: [], structuralReasons: ["未识别可验证的房间入口"] };
  return groupCirculation(group).evaluate;
}
export const circulation = (d: Document, r: Region, furniture: Furniture[]) => createCirculation(d, r)(furniture);
export interface HouseCirculation { passed: boolean; entryReason: string; notes: string[]; unreachableRooms: string[]; blockedDoors: string[] }
export function houseCirculation(d: Document, topology: PassageTopology, checks: Map<string, CirculationResult>): HouseCirculation {
  const bodies = Object.values(d.furniture).filter(f=>!isOpenShower(f)&&!clearsFloor(f)).map(footprint);
  const blockedDoors = doorZoneGroups(d).filter(g => bodies.some(body => g.zones.some(zone => overlapArea(body, zone) > 1))).map(g => g.id);
  const edges = new Map(topology.groups.map(g => [g.id, new Set<string>()]));
  for (const door of topology.doors) {
    if (blockedDoors.includes(door.id) || millimeterPrecision(door.width) < 500) continue;
    const ids = [...new Set(door.sides.map(s => topology.byRoom.get(s.roomId)!.id))];
    if (ids.length === 2) { edges.get(ids[0])!.add(ids[1]); edges.get(ids[1])!.add(ids[0]); }
  }
  const entry = topology.entry, reached = new Set<string>(), queue: string[] = [];
  if (entry && !blockedDoors.includes(entry.id) && millimeterPrecision(entry.width) >= 500) {
    for (const side of entry.sides) { const id = topology.byRoom.get(side.roomId)!.id; reached.add(id); queue.push(id); }
  }
  for (let i = 0; i < queue.length; i++) {
    const id = queue[i]; if (!checks.get(id)?.passagePassed) continue;
    for (const next of edges.get(id) ?? []) if (!reached.has(next)) { reached.add(next); queue.push(next); }
  }
  const unreachableRooms = topology.groups.filter(g => !reached.has(g.id)).flatMap(g => g.rooms.map(r => r.id));
  return { passed: !!entry && !unreachableRooms.length && !blockedDoors.length && [...checks.values()].every(c => c.passagePassed), entryReason: topology.entryReason, notes: topology.notes ?? [], unreachableRooms, blockedDoors };
}
// 编辑后仅派生诊断，不移动、删除或保存家具；同一入口也供自动布局终检使用。
export function analyzeCirculation(d: Document, rs = regions(d)) {
  const topology = passageTopology(d, rs), checks = new Map<string, CirculationResult>();
  for (const group of topology.groups) checks.set(group.id, groupCirculation(group).evaluate(Object.values(d.furniture).filter(f => contains(group.polygon, f))));
  return { topology, checks, house: houseCirculation(d, topology, checks) };
}
