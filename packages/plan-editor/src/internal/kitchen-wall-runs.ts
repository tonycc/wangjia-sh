// 连续橱柜的候选副本：拼接共线实墙，保留真实墙图、宿主关系和文档 ID。
import type { Document } from "./model";
import { distance, sub, unit, dot } from "./geometry";
const cache = new WeakMap<Document, Document>();
export function kitchenWallDocument(input: Document): Document {
  const cached = cache.get(input); if (cached) return cached;
  const d = { ...input, nodes: { ...input.nodes }, walls: { ...input.walls }, openings: { ...input.openings } };
  const ids = Object.keys(d.walls), minimumThickness = new Map(ids.map(id => [id, d.walls[id].thickness]));
  let serial = 0;
  const nextNode = () => { let id: string; do { id = `layout-run-node-${serial++}`; } while (id in d.nodes); return id; };
  for (let i = 0; i < ids.length; i++) {
    const id = ids[i]; let wall = d.walls[id];
    if (!wall || wall.structure === "virtual") continue;
    let changed = true;
    while (changed) {
      changed = false;
      const a = d.nodes[wall.a], b = d.nodes[wall.b], u = unit(sub(b, a)), length = distance(a, b);
      if (length < 1) break;
      for (let j = i + 1; j < ids.length; j++) {
        const otherId = ids[j], other = d.walls[otherId];
        if (!other || other.structure === "virtual" || other.bottom !== wall.bottom || other.top !== wall.top) continue;
        const thick = Math.max(wall.thickness, other.thickness), thin = Math.min(minimumThickness.get(id)!, minimumThickness.get(otherId)!);
        // 标准 120/240 mm 墙交接可留下至多 60 mm 背部空隙；不跨越更大的墙垛。
        if (thick - thin > 120) continue;
        const c = d.nodes[other.a], e = d.nodes[other.b], v = unit(sub(e, c));
        if (Math.abs(dot(u, v)) < 1 - 1e-8) continue;
        const cross = (p: typeof a) => (p.x - a.x) * u.y - (p.y - a.y) * u.x;
        if (Math.abs(cross(c)) > .01 || Math.abs(cross(e)) > .01) continue;
        const start = dot(sub(c, a), u), end = dot(sub(e, a), u), lo = Math.min(start, end), hi = Math.max(start, end);
        if (lo > length + .01 || hi < -.01) continue;
        const from = Math.min(0, lo), to = Math.max(length, hi), nodeA = nextNode(), nodeB = nextNode();
        d.nodes[nodeA] = { x: a.x + from * u.x, y: a.y + from * u.y };
        d.nodes[nodeB] = { x: a.x + to * u.x, y: a.y + to * u.y };
        for (const [key, o] of Object.entries(d.openings)) {
          if (o.wallId === id) d.openings[key] = { ...o, offset: o.offset - from };
          else if (o.wallId === otherId) d.openings[key] = { ...o, wallId: id, offset: start + Math.sign(dot(u, v)) * o.offset - from };
        }
        wall = { ...wall, thickness: thick, a: nodeA, b: nodeB };
        d.walls[id] = wall; delete d.walls[otherId]; minimumThickness.set(id, thin);
        changed = true; break;
      }
    }
  }
  cache.set(input, d); return d;
}
