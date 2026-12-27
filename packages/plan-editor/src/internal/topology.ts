import type { Document, Opening, Point, Wall } from "./model";
import { clone } from "./model";
import { add, sub, mul, dot, cross, distance, unit, projection, lerp, signedArea, polygon, difference, wallPolygon, contains, type MultiPolygon } from "./geometry";
export type Issue = {
  code: string;
  message: string;
  id?: string;
};
export function allocator(document: Document) {
  let serial = 0;
  const ids = new Set([...Object.keys(document.nodes), ...Object.keys(document.walls), ...Object.keys(document.rooms)]);
  return (prefix: string) => { let id: string; do {
    id = `${prefix}-${++serial}`;
  } while (ids.has(id)); ids.add(id); return id; };
}
export function remount(opening: Opening, oldWall: Wall, newWall: Wall, nodes: Document["nodes"]): Opening {
  const oldA = nodes[oldWall.a], oldU = unit(sub(nodes[oldWall.b], oldA));
  const newA = nodes[newWall.a], newU = unit(sub(nodes[newWall.b], newA));
  const reversed = dot(oldU, newU) < 0;
  return { ...opening, offset: dot(sub(add(oldA, mul(oldU, opening.offset)), newA), newU),
    sill: oldWall.bottom + opening.sill - newWall.bottom, head: oldWall.bottom + opening.head - newWall.bottom,
    hinge: reversed && opening.hinge ? (opening.hinge === "start" ? "end" : "start") : opening.hinge,
    swingSide: reversed && opening.swingSide ? (opening.swingSide === "left" ? "right" : "left") : opening.swingSide };
}
// 门窗的实际开口同样裁掉相邻共线墙段的端帽；不穿透转角墙或旁边平行墙。
export function collinearOpenings(d: Document, wallId: string): [string, Opening][] {
  const w=d.walls[wallId],a=d.nodes[w.a],b=d.nodes[w.b],u=unit(sub(b,a)),len=distance(a,b);
  return Object.entries(d.openings).filter(([,o])=>{
    const host=d.walls[o.wallId],start=d.nodes[host.a],axis=unit(sub(d.nodes[host.b],start));
    if(Math.abs(dot(u,axis))<.999999 || Math.abs(cross(sub(start,a),u))>1)return false;
    const center=add(start,mul(axis,o.offset)),offset=dot(sub(center,a),u);
    return offset+o.width/2> -w.thickness/2 && offset-o.width/2<len+w.thickness/2;
  }).map(([id,o])=>[id,remount(o,d.walls[o.wallId],w,d.nodes)]);
}
export function normalize(input: Document, issues: Issue[], clipOpeningEnds = false): Document {
  const d = clone(input), next = allocator(d);
  const nodeAt = (p: Point): string => {
    const old = Object.entries(d.nodes).find(([, v]) => distance(v, p) <= 10);
    if (old)
      return old[0];
    const id = next("node");
    d.nodes[id] = p;
    return id;
  };
  // 合并端点保留导入顺序中的首点。
  const original = Object.entries(d.nodes);
  d.nodes = {};
  const nodeMap: Record<string, string> = {};
  for (const [id, p] of original) {
    const old = Object.entries(d.nodes).find(([, v]) => distance(v, p) <= 10);
    nodeMap[id] = old?.[0] ?? id;
    if (!old)
      d.nodes[id] = p;
  }
  for (const [id, w] of Object.entries(d.walls)) {
    w.a = nodeMap[w.a];
    w.b = nodeMap[w.b];
    if (w.a === w.b)
      delete d.walls[id];
  }
  // 只补末端的小缝隙；不把已连接交点移离原墙。
  const degree: Record<string, number> = {};
  Object.values(d.walls).forEach(w => { degree[w.a] = (degree[w.a] ?? 0) + 1; degree[w.b] = (degree[w.b] ?? 0) + 1; });
  for (const [id, p] of Object.entries(d.nodes))
    if (degree[id] === 1) {
      let best: Point | undefined, delta = 50;
      for (const w of Object.values(d.walls))
        if (w.a !== id && w.b !== id) {
          const a = d.nodes[w.a], b = d.nodes[w.b], t = projection(p, a, b);
          if (t < 0 || t > 1)
            continue;
          const q = lerp(a, b, t), gap = distance(p, q);
          if (gap < delta) {
            best = q;
            delta = gap;
          }
        }
      if (best)
        d.nodes[id] = best;
    }
  const walls = Object.entries(d.walls), cuts = new Map(walls.map(([id]) => [id, [0, 1]]));
  for (let i = 0; i < walls.length; i++)
    for (let j = i + 1; j < walls.length; j++) {
      const [id, w] = walls[i], [other, v] = walls[j], a = d.nodes[w.a], b = d.nodes[w.b], c = d.nodes[v.a], e = d.nodes[v.b];
      const u = sub(b, a), r = sub(e, c), den = cross(u, r);
      if (Math.abs(den) > 1e-6) {
        const t = cross(sub(c, a), r) / den, s = cross(sub(c, a), u) / den;
        if (t >= -1e-8 && t <= 1 + 1e-8 && s >= -1e-8 && s <= 1 + 1e-8) {
          cuts.get(id)!.push(t);
          cuts.get(other)!.push(s);
        }
      }
      else if (Math.abs(cross(sub(c, a), u)) < 1e-4) {
        for (const p of [c, e]) {
          const t = projection(p, a, b);
          if (t > 0 && t < 1)
            cuts.get(id)!.push(t);
        }
        for (const p of [a, b]) {
          const t = projection(p, c, e);
          if (t > 0 && t < 1)
            cuts.get(other)!.push(t);
        }
      }
    }
  const oldOpenings = clone(d.openings);
  d.walls = {};
  d.openings = {};
  for (const [id, w] of walls) {
    const a = d.nodes[w.a], b = d.nodes[w.b], parts: {
      id: string;
      wall: Wall;
    }[] = [];
    const ts = [...new Set(cuts.get(id)!.map(t => Math.max(0, Math.min(1, t))))].sort((a, b) => a - b);
    for (let i = 0; i < ts.length - 1; i++) {
      const start = nodeAt(lerp(a, b, ts[i])), end = nodeAt(lerp(a, b, ts[i + 1]));
      if (start === end)
        continue;
      const key = parts.length ? next("wall") : id, wall = { ...w, a: start, b: end };
      d.walls[key] = wall;
      parts.push({ id: key, wall });
    }
    for (const [oid, o] of Object.entries(oldOpenings).filter(([, o]) => o.wallId === id)) {
      const found = parts.find(p => { const n = remount(o, w, p.wall, d.nodes); return n.offset >= -0.1 && n.offset <= distance(d.nodes[p.wall.a], d.nodes[p.wall.b]) + 0.1; });
      if (!found) {
        issues.push({ code: "opening_lost", message: "洞口宿主墙无有效长度", id: oid });
        continue;
      }
      const mounted = remount(o, w, found.wall, d.nodes);
      mounted.wallId = found.id;
      const len = distance(d.nodes[found.wall.a], d.nodes[found.wall.b]);
      const lo = Math.max(0, mounted.offset - mounted.width / 2), hi = Math.min(len, mounted.offset + mounted.width / 2);
      const width = clipOpeningEnds ? Math.max(0, hi - lo) : Math.min(mounted.width, 2 * Math.min(mounted.offset, len - mounted.offset));
      if (clipOpeningEnds) mounted.offset = (lo + hi) / 2;
      if (width < mounted.width) {
        issues.push({ code: "opening_trimmed", message: "墙体交点进入洞口，已收缩洞口", id: oid });
        mounted.width = width;
      }
      if (width > 1)
        d.openings[oid] = mounted;
    }
  }
  const priority = { virtual: 0, partition: 1, unknown: 2, load_bearing: 3 };
  const pairs = new Map<string, string>();
  for (const [id, w] of Object.entries(d.walls)) {
    const key = [w.a, w.b].sort().join("|"), existing = pairs.get(key);
    if (!existing) {
      pairs.set(key, id);
      continue;
    }
    const keep = d.walls[existing];
    const before = { ...keep };
    if (priority[w.structure] > priority[keep.structure])
      keep.structure = w.structure;
    keep.thickness = Math.max(keep.thickness, w.thickness);
    keep.bottom = Math.min(keep.bottom, w.bottom);
    keep.top = Math.max(keep.top, w.top);
    if (JSON.stringify(before) !== JSON.stringify(keep))
      issues.push({ code: "wall_conflict", message: "重叠墙属性取最严格值", id: existing });
    for (const o of Object.values(d.openings))
      if (o.wallId === id || o.wallId === existing) {
        const from = o.wallId === id ? w : before;
        Object.assign(o, remount(o, from, keep, d.nodes), { wallId: existing });
      }
    delete d.walls[id];
  }
  // 普通共线节点合并，交汇点与洞口范围中的节点保留。
  let changed = true;
  while (changed) {
    changed = false;
    for (const node of Object.keys(d.nodes)) {
      const links = Object.entries(d.walls).filter(([, w]) => w.a === node || w.b === node);
      if (links.length !== 2)
        continue;
      const [one, two] = links, [i, w] = one, [j, v] = two;
      if (w.structure !== v.structure || Math.abs(w.thickness - v.thickness) > 1 || Math.abs(w.bottom - v.bottom) > 1 || Math.abs(w.top - v.top) > 1)
        continue;
      const a = w.a === node ? w.b : w.a, b = v.a === node ? v.b : v.a;
      if (Math.abs(cross(unit(sub(d.nodes[a], d.nodes[node])), unit(sub(d.nodes[b], d.nodes[node])))) > 1e-6)
        continue;
      // 若两段共线墙在任意房间内同侧设置了不同的单面墙材质，保留节点不合并。
      const sameDir = (w.b === node && v.a === node) || (w.a === node && v.b === node);
      if (Object.values(d.rooms).some(room => {
        const facesMap = room.wallFaceMaterials;
        if (!facesMap) return false;
        const wLeft = facesMap[`${i}:left`] ?? null;
        const wRight = facesMap[`${i}:right`] ?? null;
        const vLeft = facesMap[`${j}:left`] ?? null;
        const vRight = facesMap[`${j}:right`] ?? null;
        return sameDir ? (wLeft !== vLeft || wRight !== vRight) : (wLeft !== vRight || wRight !== vLeft);
      }))
        continue;
      if (Object.values(d.openings).some(o => {
        const host = d.walls[o.wallId];
        if (o.wallId !== i && o.wallId !== j)
          return false;
        const p = add(d.nodes[host.a], mul(unit(sub(d.nodes[host.b], d.nodes[host.a])), o.offset));
        return distance(p, d.nodes[node]) < o.width / 2 + 50;
      }))
        continue;
      const lw = distance(d.nodes[w.a], d.nodes[w.b]), lv = distance(d.nodes[v.a], d.nodes[v.b]);
      const [keepId, keep, dropId] = lw > lv || (lw === lv && i < j) ? [i, w, j] : [j, v, i];
      const other = d.walls[dropId], merged = { ...keep };
      if (keep.a === node)
        merged.a = other.a === node ? other.b : other.a;
      else
        merged.b = other.a === node ? other.b : other.a;
      for (const o of Object.values(d.openings))
        if (o.wallId === keepId || o.wallId === dropId)
          Object.assign(o, remount(o, d.walls[o.wallId], merged, d.nodes), { wallId: keepId });
      d.walls[keepId] = merged;
      delete d.walls[dropId];
      changed = true;
      break;
    }
  }
  for (const id of Object.keys(d.nodes))
    if (!Object.values(d.walls).some(w => w.a === id || w.b === id))
      delete d.nodes[id];
  return d;
}
export function faces(d: Document): MultiPolygon[] {
  const neighbors = new Map<string, string[]>();
  for (const w of Object.values(d.walls))
    for (const [a, b] of [[w.a, w.b], [w.b, w.a]])
      neighbors.set(a, [...(neighbors.get(a) ?? []), b]);
  for (const [id, ns] of neighbors)
    ns.sort((a, b) => Math.atan2(d.nodes[a].y - d.nodes[id].y, d.nodes[a].x - d.nodes[id].x) - Math.atan2(d.nodes[b].y - d.nodes[id].y, d.nodes[b].x - d.nodes[id].x));
  const seen = new Set<string>(), result: MultiPolygon[] = [];
  for (const [start, ns] of neighbors)
    for (const end of ns) {
      if (seen.has(`${start}|${end}`))
        continue;
      let a = start, b = end;
      const points: Point[] = [];
      for (let count = 0; count <= Object.keys(d.walls).length * 2; count++) {
        const key = `${a}|${b}`;
        if (seen.has(key))
          break;
        seen.add(key);
        points.push(d.nodes[a]);
        const next = neighbors.get(b)!;
        const c = next[(next.indexOf(a) + next.length - 1) % next.length];
        a = b;
        b = c;
        if (a === start && b === end)
          break;
      }
      if (points.length >= 3 && signedArea(points) > 1)
        result.push(polygon(points));
    }
  return result.map((face, i) => difference(face, ...result.filter((other, j) => j !== i && contains(face, { x: other[0][0][0][0], y: other[0][0][0][1] }) &&
    !contains(other, { x: face[0][0][0][0], y: face[0][0][0][1] }))));
}
export function floorObstacles(d: Document): MultiPolygon[] {
  const obstacles = Object.values(d.walls).filter(w => w.structure !== "virtual").map(w => wallPolygon(d.nodes[w.a], d.nodes[w.b], w.thickness));
  obstacles.push(...Object.values(d.structuralElements).filter(e => e.kind !== "beam").map(e => polygon(e.polygon)));
  return obstacles;
}
export function floors(d: Document): MultiPolygon[] {
  const obstacles = floorObstacles(d);
  return faces(d).map(p => difference(p, ...obstacles)).filter(p => p.length > 0);
}
