import { windowRecessPairs, RECESS_TYPE, enclosedRecessPairs, ENCLOSED_TYPE } from "./window-recess";
import type { components } from "@tonycc/api-client";
import { emptyDocument, type Point, type Room, type Document } from "./model";
import { allocator, normalize, floors, floorObstacles, type Issue } from "./topology";
import { distance, projection, lerp, polygon, area, intersection, difference, anchor, segmentDistance, wallPolygon, union, contains } from "./geometry";
type Raw = Record<string, unknown>;
const record = (v: unknown): Raw => v && typeof v === "object" && !Array.isArray(v) ? v as Raw : {};
const list = (v: unknown): unknown[] => Array.isArray(v) ? v : [];
const number = (v: unknown, fallback: number): number => typeof v === "number" && Number.isFinite(v) ? v : fallback;
const text = (v: unknown, fallback = ""): string => typeof v === "string" ? v : typeof v === "number" ? String(v) : fallback;
function point(v: unknown): Point | undefined {
  const p = record(v), x = Array.isArray(v) ? v[0] : p.x, y = Array.isArray(v) ? v[1] : p.y;
  return typeof x === "number" && Number.isFinite(x) && typeof y === "number" && Number.isFinite(y) ? { x, y } : undefined;
}
export function curve(v: unknown): Point[] {
  const c = record(v);
  if (c.tp === "ARC2") {
    const circle = record(c.circle), center = point(circle.c), r = number(circle.r, 0), start = number(c.s, 0);
    let end = number(c.e, 0);
    while (end < start)
      end += 2 * Math.PI;
    if (!center || r <= 0)
      return [];
    const steps = Math.max(1, Math.ceil((end - start) / (2 * Math.acos(Math.max(-1, 1 - 10 / r)))));
    if (steps > 5000)
      throw new Error("弧墙超出导入复杂度上限");
    return Array.from({ length: steps + 1 }, (_, i) => ({ x: center.x + r * Math.cos(start + (end - start) * i / steps), y: center.y + r * Math.sin(start + (end - start) * i / steps) }));
  }
  return [point(c.p0), point(c.p1)].filter((p): p is Point => !!p);
}
function loop(v: unknown): Point[] { return list(record(v).curves).flatMap(c => curve(c).slice(0, -1)); }
function roomType(v: unknown): string {
  const t = text(v).trim().toLowerCase();
  const map: Record<string, string> = { "卧室": "bedroom", "主卧": "bedroom", "次卧": "bedroom", "儿童房": "bedroom", "客餐厅": "living_dining", "客厅": "living", "起居室": "living", "living_room": "living", "master_bedroom": "bedroom", "走廊": "hallway", "门厅": "hallway", "过道": "hallway", "餐厅": "dining", "厨房": "kitchen", "卫生间": "bathroom", "阳台": "balcony", "洗衣房": "balcony", "laundry": "balcony", "laundry_room": "balcony", "书房": "study" };
  return map[t] ?? (["bedroom", "living", "living_dining", "dining", "kitchen", "bathroom", "balcony", "study", "hallway"].includes(t) ? t : "unknown");
}
function resolveRoomType(raw: Raw): string {
  const typed = roomType(raw.roomType ?? raw.room_type ?? raw.type);
  if (typed !== "unknown") return typed;
  // 仅对明确的洗衣房、卫生间名称兜底（主卫、次卫等，2026-10-11 确认）；其它自定义名仍保持 unknown，不按名称猜测用途。
  const name = text(raw.name ?? raw.roomName).trim().toLowerCase();
  if (name === "洗衣房" || name === "laundry" || name === "laundry_room") return "balcony";
  return /^(主卫|次卫|客卫|公卫|卫生间|洗手间)\d*$/.test(name) ? "bathroom" : "unknown";
}
// 实墙实体已相接、中心线却未闭合时，只补源房间边界支持的虚拟连接。
// 不延长实墙、不扩大 50mm 补缝规则，也不跨越门洞或真实空隙。
function connectBoundaryEnds(d: Document, sourceLoops: Point[][]): boolean {
  const next = allocator(d), walls = Object.values(d.walls).filter(w => w.structure !== "virtual");
  const degree = new Map<string, number>();
  for (const w of Object.values(d.walls))
    for (const id of [w.a, w.b]) degree.set(id, (degree.get(id) ?? 0) + 1);
  const obstacles = walls.map(w => wallPolygon(d.nodes[w.a], d.nodes[w.b], w.thickness));
  // 双边转角只修复已把多个源房间合到一起的区域，避免给正常转角补冗余边。
  const sourceFloors = sourceLoops.map(points => difference(polygon(points), ...floorObstacles(d)));
  const mixed = floors(d).filter(region => sourceFloors.filter(source =>
    area(intersection(region, source)) > Math.max(1, area(source) / 2)).length > 1);
  let changed = false;
  for (const [id, count] of degree) {
    if (count < 1 || count > 2) continue;
    // 两条墙的转角也可能只在实体上接触另一面墙，中心线仍未连通。
    const incident = walls.filter(w => w.a === id || w.b === id);
    if (!incident.length) continue;
    const thickness = Math.max(...incident.map(w => w.thickness));
    const p = d.nodes[id];
    if (count === 2 && !mixed.some(region => region.some(rings => rings.some(ring => ring.some((a, i) => {
      const b = ring[(i + 1) % ring.length];
      return segmentDistance(p, { x: a[0], y: a[1] }, { x: b[0], y: b[1] }) <= thickness + 50;
    }))))) continue;
    const candidates = walls.filter(w => !incident.includes(w)).map(w => {
      const a = d.nodes[w.a], b = d.nodes[w.b];
      const q = lerp(a, b, Math.max(0, Math.min(1, projection(p, a, b))));
      return { w, q, gap: distance(p, q) };
    }).filter(v => v.gap > 10 && v.gap <= (thickness + v.w.thickness) / 2)
      .sort((a, b) => a.gap - b.gap);
    for (const { w, q } of candidates) {
      const tolerance = Math.max(thickness, w.thickness) / 2 + 50;
      const supported = sourceLoops.some(points => points.some((a, i) => {
        const b = points[(i + 1) % points.length];
        return segmentDistance(p, a, b) <= tolerance && segmentDistance(q, a, b) <= tolerance;
      }));
      if (!supported || area(difference(wallPolygon(p, q, 1, false), ...obstacles)) > 0.01) continue;
      const end = next("node"), wall = next("wall");
      d.nodes[end] = q;
      d.walls[wall] = { a: id, b: end, thickness: 0, bottom: 0, top: 2800, structure: "virtual" };
      changed = true;
      break;
    }
  }
  // 墙段止步于同一根实体承重柱（pillar）表面时，仅对邻接未闭合源房间的承重柱在柱体内部补虚拟边，
  // 保证拓扑能闭合缺失房间且不拆分已闭合房间内的飘窗/矮墙；最终地面仍由 floorObstacles 扣除整根承重柱。
  const pillars = Object.values(d.structuralElements).filter(e => e.kind === "pillar" && e.polygon.length >= 3);
  const existingFloors = pillars.length ? floors(d) : [];
  const missingSources = pillars.length
    ? sourceFloors.filter(source => !existingFloors.some(region => area(intersection(region, source)) > Math.max(1, area(source) / 2)))
    : [];
  if (pillars.length && missingSources.length) {
    const solidObstacles = [...obstacles, ...pillars.map(e => polygon(e.polygon))];
    const wallNodeIds = [...degree.keys()].filter(id => walls.some(w => w.a === id || w.b === id));
    const nodeThickness = new Map(wallNodeIds.map(id => [id, Math.max(...walls.filter(w => w.a === id || w.b === id).map(w => w.thickness))]));
    const touchesMissing = (pts: Point[]) => missingSources.some(src => src.some(rings => rings.some(ring => ring.some((a, i) => {
      const b = ring[(i + 1) % ring.length], p0 = { x: a[0], y: a[1] }, p1 = { x: b[0], y: b[1] };
      return pts.some(q => segmentDistance(q, p0, p1) <= 50);
    }))));
    for (const el of pillars) {
      if (!touchesMissing(el.polygon)) continue;
      const poly = polygon(el.polygon);
      const touching = wallNodeIds.filter(id => {
        const p = d.nodes[id], tol = (nodeThickness.get(id) ?? 0) / 2 + 20;
        return contains(poly, p) || el.polygon.some((a, i) => segmentDistance(p, a, el.polygon[(i + 1) % el.polygon.length]) <= tol);
      });
      if (touching.length < 2 || !touching.some(id => (degree.get(id) ?? 0) === 1)) continue;
      const parent = new Map(touching.map(id => [id, id]));
      const find = (x: string): string => { let r = x; while (parent.get(r) !== r) r = parent.get(r)!; return r; };
      const unite = (a: string, b: string) => { const ra = find(a), rb = find(b); if (ra !== rb) parent.set(ra, rb); };
      const touchingSet = new Set(touching);
      for (const w of Object.values(d.walls)) if (touchingSet.has(w.a) && touchingSet.has(w.b)) unite(w.a, w.b);
      const pairs: { u: string; v: string; dist: number }[] = [];
      for (let i = 0; i < touching.length; i++) for (let j = i + 1; j < touching.length; j++)
        pairs.push({ u: touching[i], v: touching[j], dist: distance(d.nodes[touching[i]], d.nodes[touching[j]]) });
      pairs.sort((a, b) => a.dist - b.dist);
      for (const { u, v } of pairs) {
        if (find(u) === find(v)) continue;
        if (area(difference(wallPolygon(d.nodes[u], d.nodes[v], 1, false), ...solidObstacles)) > 0.01) continue;
        d.walls[next("wall")] = { a: u, b: v, thickness: 0, bottom: 0, top: 2800, structure: "virtual" };
        degree.set(u, (degree.get(u) ?? 0) + 1);
        degree.set(v, (degree.get(v) ?? 0) + 1);
        unite(u, v);
        changed = true;
      }
    }
  }
  return changed;
}
export function importStructure(snapshot: components["schemas"]["StructureSnapshot"], planId: string, name: string) {
  let d = emptyDocument(planId, snapshot.id, name);
  const next = allocator(d), issues: Issue[] = [];
  const wallSources = new Map<string, string[]>();
  const addWall = (a: Point, b: Point, props: Omit<typeof d.walls[string], "a" | "b">) => {
    const start = next("node"), end = next("node"), id = next("wall");
    d.nodes[start] = a;
    d.nodes[end] = b;
    d.walls[id] = { ...props, a: start, b: end };
    return id;
  };
  for (const value of snapshot.walls ?? []) {
    const w = record(value), points = curve(w.location), ids: string[] = [];
    const interval = record(w.interval), bottom = number(w.bottom, number(interval.s, 0)), top = number(w.top, number(interval.e, 2800));
    for (let i = 0; i < points.length - 1; i++)
      ids.push(addWall(points[i], points[i + 1], { thickness: number(w.thickness, 240) || 240, bottom, top: top > bottom ? top : bottom + 2800,
        structure: w.bearing === true || w.bearing === "true" ? "load_bearing" : w.bearing === false || w.bearing === "false" ? "partition" : "unknown" }));
    wallSources.set(text(w.id), ids);
  }
  // 柱和楼板洞轮廓已由结构扣除；沿其边缘不再补虚拟墙。
  // 采用与节点合并一致的 10 mm 边缘容差，仅去掉整段被结构覆盖的候选线。
  const solidBoundaries=list(snapshot.element_mesh_summary).flatMap(value=>{
    const e=record(value),kind=text(e.kind??e.type??e.elementType??e.tp).toLowerCase(),points=loop(e.geomLoop2d);
    if(points.length<3||!(kind.includes("pillar")||kind.includes("column")||kind.includes("hole")||kind.includes("stair")))return [];
    return [polygon(points),...points.map((p,i)=>wallPolygon(p,points[(i+1)%points.length],20,false))];
  });
  const sourceRooms = list(snapshot.rooms).map((v) => { const r = record(v); return { raw: r, points: loop(r.roomContour) }; }).filter(r => r.points.length >= 3);
  // 数据源边界只补缺墙或开放分区；贴近实墙的边界投影到中心线。
  for (const { points } of sourceRooms)
    for (let i = 0; i < points.length; i++) {
      const a = points[i], b = points[(i + 1) % points.length], mid = lerp(a, b, 0.5);
      if(solidBoundaries.length&&area(difference(wallPolygon(a,b,1,false),...solidBoundaries))<=1)continue;
      if (Object.values(d.walls).some(w => segmentDistance(mid, d.nodes[w.a], d.nodes[w.b]) <= w.thickness / 2 + 50))
        continue;
      const snap = (p: Point) => {
        let q = p, best = 300;
        for (const w of Object.values(d.walls)) {
          const t = projection(p, d.nodes[w.a], d.nodes[w.b]);
          if (t < 0 || t > 1)
            continue;
          const v = lerp(d.nodes[w.a], d.nodes[w.b], t), gap = distance(p, v);
          if (gap <= w.thickness / 2 + 50 && gap < best) {
            q = v;
            best = gap;
          }
        }
        return q;
      };
      addWall(snap(a), snap(b), { thickness: 0, bottom: 0, top: 2800, structure: "virtual" });
    }
  const expandedOpenings = (snapshot.openings ?? []).flatMap(value => {
    const o = record(value), segments = list(o.segmentInfos);
    if (segments.length < 2) return [o];
    const parts = segments.flatMap(value => {
      const segment = record(value), curves = list(record(segment.curve3d).curves).map(curve).filter(p => p.length >= 2);
      const longest = curves.sort((a, b) => distance(b[0], b[b.length - 1]) - distance(a[0], a[a.length - 1]))[0];
      if (!longest || distance(longest[0], longest[longest.length - 1]) < 1) return [];
      return [{ ...o, plan_span: [longest[0], longest[longest.length - 1]], host_ids: segment.hosts ?? [], segmentInfos: [segment] }];
    });
    return parts.length ? parts : [o];
  });
  for (const value of expandedOpenings) {
    const o = record(value), span = list(o.plan_span).map(point).filter((p): p is Point => !!p);
    if (span.length < 2)
      span.push(...curve(o.location));
    if (span.length < 2) {
      const a = point(o.start), b = point(o.end);
      if (a && b)
        span.push(a, b);
    }
    if (span.length < 2)
      for (const s of list(o.segmentInfos)) {
        const c = record(record(s).curve3d ?? record(s).curve);
        span.push(...curve(c), ...list(c.curves).flatMap(curve));
      }
    if (span.length < 2) {
      issues.push({ code: "opening_unlocated", message: "洞口缺少平面位置", id: text(o.id) });
      continue;
    }
    const center = lerp(span[0], span[span.length - 1], 0.5);
    const hosts = list(o.host_ids ?? o.hostIds).concat(o.hostId ?? o.wallId ?? []).flatMap(id => wallSources.get(text(id)) ?? []);
    const choices = Object.entries(d.walls).filter(([id, w]) => w.structure !== "virtual" && (!hosts.length || hosts.includes(id)))
      .map(([id, w]) => ({ id, w, gap: segmentDistance(center, d.nodes[w.a], d.nodes[w.b]) })).sort((a, b) => a.gap - b.gap);
    const host = choices[0];
    if (!host || host.gap > host.w.thickness / 2 + 100) {
      issues.push({ code: "opening_no_host", message: "洞口未找到宿主墙", id: text(o.id) });
      continue;
    }
    const rawKind = text(o.opening_kind ?? o.type ?? o.tp).toLowerCase();
    // 与既有 2D/3D 结构适配保持一致：酷家乐 doorType=4 是推拉门。
    const sliding = text(o.doorType) === "4" || text(o.opening_subtype) === "door:4" || rawKind === "sliding_door";
    const kind = rawKind.includes("window") || o.windowType !== undefined ? "window" : sliding ? "sliding_door" : rawKind.includes("door") || o.doorType !== undefined ? "swing_door" : "opening";
    const direction = list(o.segmentInfos).map(s => text(record(s).openSide)).find(v => ["left", "right", "up", "down"].includes(v));
    if (kind === "swing_door" && direction && !(o.hinge && o.swingSide))
      issues.push({ code: "opening_direction_partial", message: "来源门向缺少完整铰链基准，按空间推定开启方向", id: text(o.id) });
    const wall = host.w, offset = projection(center, d.nodes[wall.a], d.nodes[wall.b]) * distance(d.nodes[wall.a], d.nodes[wall.b]);
    const sill = number(o.sill_mm, kind === "window" ? 900 : 0), head = number(o.head_mm, kind === "window" ? 2200 : 2100);
    d.openings[next("opening")] = { wallId: host.id, offset, width: number(o.width, distance(span[0], span[span.length - 1])), sill, head, kind,
      hinge: o.hinge === "end" || o.hinge === "start" ? o.hinge : null, swingSide: o.swingSide === "right" || o.swingSide === "left" ? o.swingSide : null };
  }
  for (const value of snapshot.element_mesh_summary ?? []) {
    const e = record(value), kind = text(e.kind ?? e.type ?? e.elementType ?? e.tp).toLowerCase(), points = loop(e.geomLoop2d);
    if (points.length < 3)
      continue;
    const mapped = kind.includes("pillar") || kind.includes("column") ? "pillar" : kind.includes("hole") || kind.includes("stair") ? "floor_hole" : kind.includes("beam") ? "beam" : null;
    if (!mapped) {
      issues.push({ code: "unknown_element", message: "忽略未知结构元素", id: text(e.id) });
      continue;
    }
    const interval = record(e.interval);
    d.structuralElements[next("element")] = { kind: mapped, polygon: points,
      bottom: typeof interval.s === "number" ? interval.s : null, top: typeof interval.e === "number" ? interval.e : null };
  }
  if (Object.keys(d.walls).length > 5000 || Object.keys(d.nodes).length > 5000)
    throw new Error("户型超出导入复杂度上限");
  d = normalize(d, issues, true);
  if (connectBoundaryEnds(d, sourceRooms.map(r => r.points))) d = normalize(d, issues, true);
  if (Object.keys(d.walls).length > 5000 || Object.keys(d.nodes).length > 5000)
    throw new Error("规范化后的墙图超出复杂度上限");
  const regions = floors(d);
  const assigned = new Set<number>();
  // 两侧按同一地面口径扣除墙、柱和楼板洞，避免结构障碍造成面积误报。
  const obstacles = floorObstacles(d);
  const sourceFloors = sourceRooms.map(r => difference(polygon(r.points), ...obstacles));
  const matches = regions.map(region => sourceRooms.map((r, i) => ({ r, i, overlap: area(intersection(region, sourceFloors[i])) }))
    .sort((a, b) => b.overlap - a.overlap).find(match => match.overlap > 1));
  const recesses = windowRecessPairs(d, regions, matches.map(m => number(m?.r.raw.floorElevation, 0)), true);
  // 只有同一个源房间被分成主区域与凹口时才建立附属语义；独立源房间不改用途。
  for (const [child, parent] of recesses) if (!matches[child] || matches[child]!.i !== matches[parent]?.i) recesses.delete(child);
  const enclosed = enclosedRecessPairs(d, regions);
  for (const [child, parent] of enclosed) if (!matches[child] || matches[child]!.i !== matches[parent]?.i) enclosed.delete(child);
  const attachments = new Map([...recesses, ...enclosed]);
  for (const [index, region] of regions.entries()) {
    const best = matches[index], raw = best?.r.raw ?? {};
    if (best) {
      // 附属凹口与主区域合起来核对同一个源房间，不把正确拆分报成面积丢失。
      const owner = attachments.get(index) ?? index;
      const attached = [...attachments].filter(([, parent]) => parent === owner).map(([child]) => regions[child]);
      const coverage = attached.length ? union(regions[owner], ...attached) : regions[owner];
      if (area(intersection(coverage, sourceFloors[best.i])) / Math.max(1, area(sourceFloors[best.i]), area(coverage)) < 0.95)
        issues.push({ code: "room_overlap", message: "推导房间与数据源面积重叠率不足 95%", id: text(raw.id) });
    }
    else
      issues.push({ code: "room_unmatched", message: "推导区域与数据源房间不重叠，请核对边界和用途" });
    let p: Point;
    try {
      p = anchor(region);
    }
    catch {
      issues.push({ code: "room_too_narrow", message: "房间过窄，无法生成内部锚点" });
      continue;
    }
    if (best) assigned.add(best.i);
    const room: Room = { type: enclosed.has(index) ? ENCLOSED_TYPE : recesses.has(index) ? RECESS_TYPE : resolveRoomType(raw), name: enclosed.has(index) ? "附属封闭凹位" : recesses.has(index) ? text(raw.name ?? raw.roomName, "未命名房间").slice(0, 126) + "飘窗" : text(raw.name ?? raw.roomName, "未命名房间"), floorMaterialId: "floor-wood-1",
      floorElevation: number(raw.floorElevation, 0), ceilingHeight: number(raw.ceilingHeight, 2800), anchor: p };
    d.rooms[next("room")] = room;
  }
  sourceRooms.forEach((r, i) => { if (!assigned.has(i))
    issues.push({ code: "room_missing", message: "数据源房间未形成可用封闭区域", id: text(r.raw.id) }); });
  if (!regions.length)
    throw new Error("户型未形成封闭区域，请检查数据源");
  return { document: d, issues };
}
