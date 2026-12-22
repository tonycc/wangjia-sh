/** 原型用的样例户型：按墙中心线描述房间，推导出与接口一致的结构快照。坐标单位 mm，+y 朝北。 */
import type { components } from "@tonycc/api-client";

export type StructureSnapshot = components["schemas"]["StructureSnapshot"];
type Pt = readonly [number, number];

interface RoomSpec {
  name: string;
  type: string;
  points: Pt[];
}
interface OpeningSpec {
  kind: "window" | "door" | "sliding_door";
  a: Pt;
  b: Pt;
  /** 落地窗离地高度。 */
  sill?: number;
}
export interface PlanSpec {
  layout: string;
  area: number;
  rooms: RoomSpec[];
  openings: OpeningSpec[];
}

const rect = (x0: number, y0: number, x1: number, y1: number): Pt[] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const win = (a: Pt, b: Pt, sill?: number): OpeningSpec => ({ kind: "window", a, b, sill });
const door = (a: Pt, b: Pt): OpeningSpec => ({ kind: "door", a, b });
const slide = (a: Pt, b: Pt): OpeningSpec => ({ kind: "sliding_door", a, b });

export const SPECS = {
  one: {
    layout: "1室1厅1卫", area: 52.4,
    rooms: [
      { name: "卧室", type: "bedroom", points: rect(0, 0, 3300, 3900) },
      { name: "客餐厅", type: "living_dining", points: [[3300, 0], [6600, 0], [6600, 4500], [4500, 4500], [4500, 6900], [2100, 6900], [2100, 3900], [3300, 3900]] },
      { name: "卫生间", type: "bathroom", points: rect(0, 3900, 2100, 6300) },
      { name: "厨房", type: "kitchen", points: rect(4500, 4500, 6600, 6900) },
      { name: "阳台", type: "balcony", points: rect(3300, -1300, 6600, 0) },
    ],
    openings: [
      win([800, 0], [2500, 0]), win([700, 6300], [1300, 6300]), win([5000, 6900], [6100, 6900]), win([3600, -1300], [6300, -1300]),
      slide([3700, 0], [6200, 0]), slide([4500, 4900], [4500, 6300]),
      door([2300, 3900], [3100, 3900]), door([2100, 4300], [2100, 5000]), door([2600, 6900], [3500, 6900]),
    ],
  },
  two: {
    layout: "2室2厅1卫", area: 68.2,
    rooms: [
      { name: "主卧", type: "bedroom", points: rect(0, 0, 3600, 3900) },
      { name: "客餐厅", type: "living_dining", points: [[3600, 0], [7500, 0], [7500, 5700], [4800, 5700], [4800, 5100], [1500, 5100], [1500, 3900], [3600, 3900]] },
      { name: "次卧", type: "bedroom", points: rect(0, 5100, 3000, 7800) },
      { name: "卫生间", type: "bathroom", points: rect(3000, 5100, 4800, 7800) },
      { name: "厨房", type: "kitchen", points: rect(4800, 5700, 7500, 7800) },
      { name: "未命名空间", type: "unknown", points: rect(0, 3900, 1500, 5100) },
      { name: "阳台", type: "balcony", points: rect(3600, -1400, 7500, 0) },
    ],
    openings: [
      win([900, 0], [2700, 0]), win([800, 7800], [2200, 7800]), win([3600, 7800], [4200, 7800]), win([5500, 7800], [6800, 7800]), win([3900, -1400], [7200, -1400]),
      slide([4100, 0], [7000, 0]), slide([5300, 5700], [6900, 5700]),
      door([2600, 3900], [3400, 3900]), door([1700, 5100], [2500, 5100]), door([3300, 5100], [4000, 5100]), door([1500, 4150], [1500, 4850]), door([7500, 4500], [7500, 5400]),
    ],
  },
  three: {
    layout: "3室2厅1卫", area: 89.5,
    rooms: [
      { name: "主卧", type: "bedroom", points: rect(0, 0, 3600, 4200) },
      { name: "客餐厅", type: "living_dining", points: [[3600, 0], [7200, 0], [7200, 8400], [4500, 8400], [4500, 5400], [0, 5400], [0, 4200], [3600, 4200]] },
      { name: "次卧", type: "bedroom", points: rect(7200, 0, 10200, 3600) },
      { name: "书房", type: "study", points: rect(0, 5400, 2700, 8400) },
      { name: "卫生间", type: "bathroom", points: rect(2700, 5400, 4500, 8400) },
      { name: "厨房", type: "kitchen", points: rect(7200, 3600, 10200, 6400) },
      { name: "阳台", type: "balcony", points: rect(3600, -1500, 7200, 0) },
    ],
    openings: [
      win([900, 0], [2700, 0]), win([8000, 0], [9500, 0]), win([700, 8400], [2000, 8400]), win([3300, 8400], [3900, 8400]), win([10200, 4300], [10200, 5700]), win([3900, -1500], [6900, -1500]),
      win([0, 4500], [0, 5100]),
      slide([4000, 0], [6800, 0]), slide([7200, 4300], [7200, 5700]),
      door([2600, 4200], [3400, 4200]), door([7200, 2650], [7200, 3450]), door([1700, 5400], [2500, 5400]), door([2950, 5400], [3650, 5400]), door([6000, 8400], [6950, 8400]),
    ],
  },
  threePlus: {
    layout: "3室2厅2卫", area: 112.3,
    rooms: [
      { name: "主卧", type: "bedroom", points: rect(0, 0, 3900, 4500) },
      { name: "主卫", type: "bathroom", points: rect(0, 4500, 2100, 6700) },
      { name: "次卧", type: "bedroom", points: [[0, 6700], [2100, 6700], [2100, 5700], [3900, 5700], [3900, 9700], [0, 9700]] },
      { name: "客餐厅", type: "living_dining", points: [[3900, 0], [8100, 0], [8100, 9700], [5900, 9700], [5900, 6900], [3900, 6900], [3900, 5700], [2100, 5700], [2100, 4500], [3900, 4500]] },
      { name: "公卫", type: "bathroom", points: rect(3900, 6900, 5900, 9700) },
      { name: "儿童房", type: "bedroom", points: rect(8100, 0, 11400, 3900) },
      { name: "厨房", type: "kitchen", points: rect(8100, 3900, 11400, 6600) },
      { name: "阳台", type: "balcony", points: rect(3900, -1500, 8100, 0) },
    ],
    openings: [
      win([900, 0], [3000, 0]), win([9000, 0], [10600, 0]), win([0, 5300], [0, 5900]), win([1100, 9700], [2800, 9700]), win([4600, 9700], [5200, 9700]), win([11400, 4500], [11400, 6000]), win([4300, -1500], [7700, -1500]),
      slide([4400, 0], [7600, 0]), slide([8100, 4600], [8100, 6100]),
      door([2900, 4500], [3700, 4500]), door([900, 4500], [1600, 4500]), door([2300, 5700], [3100, 5700]), door([5900, 7150], [5900, 7850]), door([8100, 2900], [8100, 3700]), door([6800, 9700], [7750, 9700]),
    ],
  },
  four: {
    layout: "4室2厅2卫", area: 143.6,
    rooms: [
      { name: "主卧", type: "bedroom", points: rect(0, 0, 4200, 4800) },
      { name: "主卫", type: "bathroom", points: rect(0, 4800, 2400, 7200) },
      { name: "书房", type: "study", points: [[0, 7200], [2400, 7200], [2400, 6000], [4200, 6000], [4200, 10200], [0, 10200]] },
      { name: "客餐厅", type: "living_dining", points: [[4200, 0], [8700, 0], [8700, 3900], [13200, 3900], [13200, 5100], [8700, 5100], [8700, 10200], [6300, 10200], [6300, 7200], [4200, 7200], [4200, 6000], [2400, 6000], [2400, 4800], [4200, 4800]] },
      { name: "公卫", type: "bathroom", points: rect(4200, 7200, 6300, 10200) },
      { name: "次卧", type: "bedroom", points: rect(8700, 0, 12000, 3900) },
      { name: "儿童房", type: "bedroom", points: rect(12000, 0, 15000, 3900) },
      { name: "厨房", type: "kitchen", points: rect(8700, 5100, 12000, 8100) },
      { name: "阳台", type: "balcony", points: rect(4200, -1600, 8700, 0) },
    ],
    openings: [
      win([1000, 0], [3200, 0]), win([9500, 0], [11200, 0]), win([12700, 0], [14300, 0]), win([0, 5700], [0, 6300]), win([1200, 10200], [3000, 10200]), win([5000, 10200], [5600, 10200]), win([12000, 5800], [12000, 7400]), win([4600, -1600], [8300, -1600]), win([13200, 4200], [13200, 4800]),
      slide([4700, 0], [8200, 0]), slide([8700, 5700], [8700, 7300]),
      door([3200, 4800], [4000, 4800]), door([1200, 4800], [1900, 4800]), door([2600, 6000], [3400, 6000]), door([6300, 7500], [6300, 8200]), door([9000, 3900], [9800, 3900]), door([12200, 3900], [13000, 3900]), door([7350, 10200], [8300, 10200]),
    ],
  },
} satisfies Record<string, PlanSpec>;

export type SpecKey = keyof typeof SPECS;

/** 左右镜像，同一栋楼里常见的对称户型。 */
export function mirror(spec: PlanSpec): PlanSpec {
  const flip = ([x, y]: Pt): Pt => [-x, y];
  return {
    ...spec,
    rooms: spec.rooms.map((room) => ({ ...room, points: [...room.points].reverse().map(flip) })),
    openings: spec.openings.map((item) => ({ ...item, a: flip(item.a), b: flip(item.b) })),
  };
}

const p = ([x, y]: Pt) => ({ x, y });
const onSegment = (q: Pt, a: Pt, b: Pt) =>
  (b[0] - a[0]) * (q[1] - a[1]) === (b[1] - a[1]) * (q[0] - a[0])
  && Math.min(a[0], b[0]) <= q[0] && q[0] <= Math.max(a[0], b[0])
  && Math.min(a[1], b[1]) <= q[1] && q[1] <= Math.max(a[1], b[1]);

export function toSnapshot(id: string, spec: PlanSpec): StructureSnapshot {
  const corners = spec.rooms.flatMap((room) => room.points);
  const edges = new Map<string, { a: Pt; b: Pt; rooms: number }>();
  for (const room of spec.rooms) {
    room.points.forEach((a, index) => {
      const b = room.points[(index + 1) % room.points.length];
      const stops = [...new Map(corners.filter((q) => onSegment(q, a, b)).map((q) => [q.join(), q])).values()]
        .sort((m, n) => Math.hypot(m[0] - a[0], m[1] - a[1]) - Math.hypot(n[0] - a[0], n[1] - a[1]));
      for (let i = 1; i < stops.length; i += 1) {
        const key = [stops[i - 1].join(), stops[i].join()].sort().join("|");
        const edge = edges.get(key);
        if (edge) edge.rooms += 1;
        else edges.set(key, { a: stops[i - 1], b: stops[i], rooms: 1 });
      }
    });
  }
  return {
    id,
    floor_plan_snapshot_id: `${id}-floor`,
    rooms: spec.rooms.map((room, index) => ({
      id: `room-${index}`,
      roomName: room.name,
      roomType: room.type,
      roomContour: { curves: room.points.map((point, i) => ({ p0: p(point), p1: p(room.points[(i + 1) % room.points.length]) })) },
    })),
    walls: [...edges.values()].map((edge, index) => ({
      id: `wall-${index}`,
      location: { p0: p(edge.a), p1: p(edge.b) },
      thickness: edge.rooms === 1 ? 240 : 120,
      bearing: edge.rooms === 1,
    })),
    openings: spec.openings.map((item, index) => ({
      id: `opening-${index}`,
      opening_kind: item.kind,
      plan_span: [p(item.a), p(item.b)],
      sill_mm: item.kind === "window" ? item.sill ?? 900 : 0,
      head_mm: item.kind === "window" ? 2300 : 2100,
    })),
    element_mesh_summary: [],
  } as unknown as StructureSnapshot;
}
