import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { withoutFurniture } from "./compose";
import { area, contains, distance } from "./internal/geometry";
import { importStructure } from "./internal/import";
import { defaultLayout } from "./internal/layout";
import { doorZoneGroups } from "./internal/layout-space";
import type { Furniture, Point } from "./internal/model";
import { regions } from "./internal/projection";

type Snapshot = components["schemas"]["StructureSnapshot"];

const pt = (x: number, y: number) => ({ x, y });
const loop = (pts: [number, number][]) => ({
  curves: pts.map(([x, y], i) => {
    const [nx, ny] = pts[(i + 1) % pts.length];
    return { p0: pt(x, y), p1: pt(nx, ny) };
  }),
});
const wall = (id: string, a: [number, number], b: [number, number], thickness = 240, bearing = true) => ({
  id,
  location: { p0: pt(a[0], a[1]), p1: pt(b[0], b[1]) },
  thickness,
  bearing,
});
const opening = (id: string, kind: string, a: [number, number], b: [number, number], sill_mm = 0, head_mm = 2100) => ({
  id,
  opening_kind: kind,
  plan_span: [pt(a[0], a[1]), pt(b[0], b[1])],
  sill_mm,
  head_mm,
});

/**
 * 典型紧凑两居竖厅（北入户+北厨、南阳台带两侧低窗台侧窗与中央无扇门洞、
 * 右侧 8350 mm 连续长墙、左侧中部厨卫卧过道豁口、左下仅 1704 mm 主卧实墙）。
 */
function verticalHallSnapshot(): Snapshot {
  return {
    id: "00000000-0000-4000-8000-000000000099",
    floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000098",
    rooms: [
      {
        id: "r-ld",
        roomName: "客餐厅",
        roomType: "living_dining",
        roomContour: loop([
          [0, 0], [2959, 0], [2959, 8350], [1310, 8350],
          [1310, 5860], [-120, 5860], [-120, 4150], [-1150, 4150],
          [-1150, 2813], [-120, 2813], [-120, 0],
        ]),
      },
      {
        id: "r-balcony",
        roomName: "阳台",
        roomType: "balcony",
        roomContour: loop([[0, -1605], [2959, -1605], [2959, -120], [0, -120]]),
      },
      {
        id: "r-master",
        roomName: "主卧",
        roomType: "bedroom",
        roomContour: loop([[-3842, 0], [-120, 0], [-120, 2753], [-3842, 2753]]),
      },
      {
        id: "r-bath",
        roomName: "卫生间",
        roomType: "bathroom",
        roomContour: loop([[-3243, 2813], [-1150, 2813], [-1150, 4811], [-3243, 4811]]),
      },
      {
        id: "r-second",
        roomName: "次卧",
        roomType: "bedroom",
        roomContour: loop([
          [-3243, 4811], [-120, 4811], [-120, 7126], [-659, 7126],
          [-659, 7798], [-3243, 7798],
        ]),
      },
      {
        id: "r-kitchen",
        roomName: "厨房",
        roomType: "kitchen",
        roomContour: loop([
          [-120, 5860], [1310, 5860], [1310, 9050], [-539, 9050],
          [-539, 7126], [-120, 7126],
        ]),
      },
    ],
    walls: [
      wall("w-east", [3079, -1725], [3079, 8470], 240, true),
      wall("w-north-entry", [1250, 8470], [3079, 8470], 240, true),
      wall("w-balcony-mid", [-120, -120], [3079, -120], 240, true),
      wall("w-balcony-south", [-120, -1725], [3079, -1725], 240, true),
      wall("w-balcony-west", [-120, -1725], [-120, -120], 240, true),
      wall("w-master-south", [-3962, -120], [-120, -120], 240, true),
      wall("w-master-west", [-3962, -120], [-3962, 2813], 240, true),
      wall("w-master-north", [-3962, 2813], [-60, 2813], 240, true),
      wall("w-master-east-solid", [-120, -120], [-120, 1704], 240, true),
      wall("w-master-east-door", [-60, 1704], [-60, 2813], 120, false),
      wall("w-bath-west", [-3363, 2813], [-3363, 4811], 240, true),
      wall("w-bath-north", [-3363, 4811], [-1150, 4811], 120, false),
      wall("w-bath-east", [-1150, 2813], [-1150, 4811], 120, false),
      wall("w-hall-north", [-1150, 4150], [-60, 4150], 120, false),
      wall("w-sec-west", [-3363, 4811], [-3363, 7918], 240, true),
      wall("w-sec-north", [-3363, 7918], [-539, 7918], 240, true),
      wall("w-sec-east-door", [-60, 4150], [-60, 5245], 120, false),
      wall("w-sec-east-solid", [-120, 5245], [-120, 7126], 240, true),
      wall("w-sec-step", [-659, 7126], [-120, 7126], 240, true),
      wall("w-sec-step-v", [-659, 7126], [-659, 9170], 240, true),
      wall("w-kit-north", [-659, 9170], [1370, 9170], 240, true),
      wall("w-kit-east-top", [1370, 8350], [1370, 9170], 240, true),
      wall("w-kit-east", [1310, 5800], [1310, 8470], 120, false),
      wall("w-kit-south", [-120, 5860], [1370, 5860], 120, false),
    ],
    openings: [
      opening("o-entry", "door", [1450, 8470], [2400, 8470], 0, 2100),
      opening("o-kit-slide", "sliding_door", [1310, 6050], [1310, 8250], 0, 2100),
      opening("o-kit-win", "window", [-659, 7300], [-659, 8100], 900, 2200),
      opening("o-bal-w1", "window", [220, -120], [720, -120], 500, 2200),
      opening("o-bal-open", "opening", [720, -120], [2330, -120], 0, 2200),
      opening("o-bal-w2", "window", [2330, -120], [2790, -120], 500, 2200),
      opening("o-bal-south", "window", [200, -1725], [2750, -1725], 300, 2200),
      opening("o-master-door", "door", [-60, 1780], [-60, 2650], 0, 2100),
      opening("o-master-win-s", "window", [-3200, -120], [-800, -120], 900, 2200),
      opening("o-master-win-w", "window", [-3962, 600], [-3962, 2100], 900, 2200),
      opening("o-bath-door", "door", [-1150, 3050], [-1150, 3900], 0, 2100),
      opening("o-bath-win", "window", [-3363, 3400], [-3363, 4200], 1100, 2200),
      opening("o-sec-door", "door", [-60, 4280], [-60, 5130], 0, 2100),
      opening("o-sec-win-w", "window", [-3363, 5300], [-3363, 7300], 900, 2200),
      opening("o-sec-win-n", "window", [-2600, 7918], [-1400, 7918], 900, 2200),
    ],
    element_mesh_summary: [],
  } as unknown as Snapshot;
}

function transformSnapshot(snap: Snapshot, map: (p: Point) => Point): Snapshot {
  const raw = JSON.parse(JSON.stringify(snap)) as Record<string, unknown>;
  return {
    ...raw,
    rooms: (raw.rooms as Record<string, unknown>[]).map((room) => ({
      ...room,
      roomContour: {
        curves: ((room.roomContour as { curves: { p0: Point; p1: Point }[] }).curves).map((c) => ({
          p0: map(c.p0),
          p1: map(c.p1),
        })),
      },
    })),
    walls: (raw.walls as Record<string, unknown>[]).map((w) => ({
      ...w,
      location: {
        p0: map((w.location as { p0: Point; p1: Point }).p0),
        p1: map((w.location as { p0: Point; p1: Point }).p1),
      },
    })),
    openings: (raw.openings as Record<string, unknown>[]).map((o) => ({
      ...o,
      plan_span: (o.plan_span as Point[]).map(map),
    })),
  } as unknown as Snapshot;
}

function solveLivingDining(snap: Snapshot) {
  const doc = withoutFurniture(importStructure(snap, "plan-vh", "竖厅测试").document);
  const laid = defaultLayout(doc);
  const rs = regions(laid.document);
  const ld = rs.find((r) => r.room.type === "living_dining")!;
  const kitchen = rs.find((r) => r.room.type === "kitchen")!;
  const balcony = rs.find((r) => r.room.type === "balcony")!;
  const items = Object.values(laid.document.furniture).filter((f) => contains(ld.polygon, f));
  const byCategory = (categoryId: string): Furniture | undefined => items.find((f) => f.categoryId === categoryId);
  const result = laid.results.find((r) => r.roomId === ld.id)!;
  return { doc, laid, ld, kitchen, balcony, items, byCategory, result };
}

describe("vertical-hall living_dining layout zoning and pairing", { timeout: 15_000 }, () => {
  it("places 4-seat dining near kitchen and pairs sofa + TV + coffee table near balcony", () => {
    const { kitchen, balcony, byCategory, result, laid } = solveLivingDining(verticalHallSnapshot());
    const sofa = byCategory("sofa")!;
    const tv = byCategory("tv-cabinet")!;
    const coffee = byCategory("coffee-table")!;
    const dining = byCategory("dining-set")!;

    expect(sofa).toBeDefined();
    expect(tv).toBeDefined();
    expect(coffee).toBeDefined();
    expect(dining).toBeDefined();
    expect(dining.width).toBeGreaterThanOrEqual(1600);

    // 餐区靠近厨房、会客区靠近阳台，禁止上下倒置
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));

    // 全屋及客餐厅连续 800 mm 通路均通过，核心件齐全
    expect(result.circulation.passed).toBe(true);
    expect(laid.house.passed).toBe(true);
    expect(result.grade).not.toBe("需调整");
  });

  it.each([
    ["180° rotated (south kitchen, north balcony)", (p: Point) => ({ x: -p.x, y: -p.y })],
    ["90° rotated (west kitchen, east balcony)", (p: Point) => ({ x: p.y, y: -p.x })],
  ])("preserves kitchen-dining and balcony-living zoning under %s", (_, mapper) => {
    const { kitchen, balcony, byCategory, result, laid } = solveLivingDining(
      transformSnapshot(verticalHallSnapshot(), mapper),
    );
    const sofa = byCategory("sofa")!;
    const tv = byCategory("tv-cabinet")!;
    const coffee = byCategory("coffee-table")!;
    const dining = byCategory("dining-set")!;

    expect(sofa).toBeDefined();
    expect(tv).toBeDefined();
    expect(coffee).toBeDefined();
    expect(dining).toBeDefined();
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));
    expect(result.circulation.passed).toBe(true);
    expect(laid.house.passed).toBe(true);
  });

  it("keeps dining near kitchen and sofa near balcony even when no opposite TV wall fits", () => {
    const snap = JSON.parse(JSON.stringify(verticalHallSnapshot()));
    for (const w of snap.walls) {
      if (w.id === "w-master-east-solid") w.location.p1.y = 900;
      if (w.id === "w-master-east-door") w.location.p0.y = 900;
    }
    for (const o of snap.openings) {
      if (o.id === "o-master-door") {
        o.plan_span[0].y = 1000;
        o.plan_span[1].y = 1870;
      }
    }
    const { kitchen, balcony, byCategory, result } = solveLivingDining(snap);
    const sofa = byCategory("sofa")!;
    const dining = byCategory("dining-set")!;

    expect(sofa).toBeDefined();
    expect(dining).toBeDefined();
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));
    expect(result.circulation.passed).toBe(true);
  });

  it("keeps sofa near balcony rather than replacing seating with a lone dining table in ultra-narrow halls", () => {
    const snap = JSON.parse(JSON.stringify(verticalHallSnapshot()));
    for (const r of snap.rooms) {
      for (const c of r.roomContour.curves) {
        if (c.p0.x === 2959) c.p0.x = 2450;
        if (c.p1.x === 2959) c.p1.x = 2450;
      }
    }
    for (const w of snap.walls) {
      if (w.location.p0.x === 3079) w.location.p0.x = 2570;
      if (w.location.p1.x === 3079) w.location.p1.x = 2570;
    }
    for (const o of snap.openings) {
      if (o.id === "o-bal-w1") { o.plan_span[0].x = 120; o.plan_span[1].x = 320; }
      if (o.id === "o-bal-open") { o.plan_span[0].x = 320; o.plan_span[1].x = 1520; }
      if (o.id === "o-bal-w2") { o.plan_span[0].x = 1520; o.plan_span[1].x = 2300; }
      if (o.id === "o-bal-south") o.plan_span[1].x = 2250;
      if (o.id === "o-entry") { o.plan_span[0].x = 1450; o.plan_span[1].x = 2350; }
    }
    const { kitchen, balcony, byCategory, result } = solveLivingDining(snap);
    const sofa = byCategory("sofa")!;

    expect(sofa).toBeDefined();
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(result.circulation.passed).toBe(true);
  });

  it("refines wide open portals (kind === 'opening') from full approach width down to 800 mm reserved passage", () => {
    const doc = withoutFurniture(importStructure(verticalHallSnapshot(), "plan-open", "门洞禁区").document);
    const approaches = doorZoneGroups(doc, false);
    const reserved = doorZoneGroups(doc, true);
    const openEntry = Object.entries(doc.openings).find(([, o]) => o.kind === "opening")!;
    const idx = approaches.findIndex((g) => g.id === openEntry[0]);
    expect(idx).toBeGreaterThanOrEqual(0);
    expect(area(approaches[idx].zones[0])).toBeGreaterThan(area(reserved[idx].zones[0]) + 1e5);
  });

  it.each([
    ["sliding door + 400 mm low side windows (3600×6200)", "sliding_door", 6200, 400, 800, 2800],
    ["sliding door + 500 mm side windows clearing TV height (3600×6200)", "sliding_door", 6200, 500, 900, 2700],
    ["1800 mm wide open portal (3600×6800)", "opening", 6800, 400, 800, 2800],
  ])("keeps full-size 2400 sofa + 1800 TV and '完整' grade in spacious vertical halls with %s", (_, balconyPortalKind, hallLength, sideSill, leftWinEnd, rightWinStart) => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000199",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000198",
      rooms: [
        { id: "r-ld", roomName: "客餐厅", roomType: "living_dining", roomContour: loop([[0, 0], [3600, 0], [3600, hallLength], [0, hallLength]]) },
        { id: "r-bal", roomName: "阳台", roomType: "balcony", roomContour: loop([[0, -1500], [3600, -1500], [3600, -120], [0, -120]]) },
        { id: "r-kit", roomName: "厨房", roomType: "kitchen", roomContour: loop([[0, hallLength + 120], [2400, hallLength + 120], [2400, hallLength + 2200], [0, hallLength + 2200]]) },
      ],
      walls: [
        wall("w-w", [-120, -1620], [-120, hallLength + 2320], 240, true),
        wall("w-e", [3720, -1620], [3720, hallLength + 120], 240, true),
        wall("w-bal-s", [-120, -1620], [3720, -1620], 240, true),
        wall("w-bal-m", [-120, -120], [3720, -120], 240, true),
        wall("w-n", [-120, hallLength + 60], [3720, hallLength + 60], 120, false),
        wall("w-kit-e", [2460, hallLength + 60], [2460, hallLength + 2320], 120, false),
        wall("w-kit-n", [-120, hallLength + 2320], [2460, hallLength + 2320], 240, true),
      ],
      openings: [
        opening("o-entry", "door", [2600, hallLength + 60], [3500, hallLength + 60], 0, 2100),
        opening("o-kit", "sliding_door", [500, hallLength + 60], [1900, hallLength + 60], 0, 2100),
        opening("o-kit-w", "window", [600, hallLength + 2320], [1800, hallLength + 2320], 900, 2200),
        opening("o-west-door", "door", [-120, 3900], [-120, 4800], 0, 2100),
        opening("o-bal-w1", "window", [200, -120], [leftWinEnd, -120], sideSill, 2200),
        opening("o-bal-mid", balconyPortalKind, [900, -120], [2700, -120], 0, 2200),
        opening("o-bal-w2", "window", [rightWinStart, -120], [3400, -120], sideSill, 2200),
        opening("o-bal-s", "window", [400, -1620], [3200, -1620], 300, 2200),
      ],
      element_mesh_summary: [],
    } as unknown as Snapshot;

    const { kitchen, balcony, byCategory, result } = solveLivingDining(snap);
    const sofa = byCategory("sofa")!;
    const tv = byCategory("tv-cabinet")!;
    const coffee = byCategory("coffee-table")!;
    const dining = byCategory("dining-set")!;

    expect(sofa.width).toBe(2400);
    expect(tv.width).toBe(1800);
    expect(coffee.width).toBe(1100);
    expect(dining.width).toBe(1600);
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));
    expect(result.grade).toBe("完整");
  });

  it("zones living_dining toward a wide exterior daylight window when no balcony exists", () => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000299",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000298",
      rooms: [
        { id: "r-ld", roomName: "客餐厅", roomType: "living_dining", roomContour: loop([[0, 0], [3600, 0], [3600, 6600], [0, 6600]]) },
        { id: "r-kit", roomName: "厨房", roomType: "kitchen", roomContour: loop([[0, 6720], [2400, 6720], [2400, 8800], [0, 8800]]) },
      ],
      walls: [
        wall("w-w", [-120, -120], [-120, 8920], 240, true),
        wall("w-e", [3720, -120], [3720, 6720], 240, true),
        wall("w-s", [-120, -120], [3720, -120], 240, true),
        wall("w-n", [-120, 6660], [3720, 6660], 120, false),
        wall("w-ke", [2460, 6660], [2460, 8920], 120, false),
        wall("w-kn", [-120, 8920], [2460, 8920], 240, true),
      ],
      openings: [
        opening("o-entry", "door", [2600, 6660], [3500, 6660], 0, 2100),
        opening("o-kit", "sliding_door", [500, 6660], [1900, 6660], 0, 2100),
        opening("o-kit-w", "window", [600, 8920], [1800, 8920], 900, 2200),
        opening("o-south-win", "window", [500, -120], [3100, -120], 900, 2200),
      ],
      element_mesh_summary: [],
    } as unknown as Snapshot;

    const doc = withoutFurniture(importStructure(snap, "plan-win", "外窗采光竖厅").document);
    const laid = defaultLayout(doc);
    const rs = regions(laid.document);
    const ld = rs.find((r) => r.room.type === "living_dining")!;
    const kitchen = rs.find((r) => r.room.type === "kitchen")!;
    const items = Object.values(laid.document.furniture).filter((f) => contains(ld.polygon, f));
    const sofa = items.find((f) => f.categoryId === "sofa")!;
    const dining = items.find((f) => f.categoryId === "dining-set")!;

    expect(sofa.width).toBe(2400);
    expect(dining.width).toBe(1600);
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(laid.results.find((r) => r.roomId === ld.id)!.grade).toBe("完整");
  });

  it("places a 4-seat dining-set and 1800 mm TV cabinet when the TV wall is split by a T-junction", () => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000301",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000302",
      rooms: [
        {
          id: "r-ld",
          roomName: "客餐厅",
          roomType: "living_dining",
          roomContour: loop([
            [0, 0], [3160, 0], [3160, 7120], [1740, 7120],
            [1740, 5510], [0, 5510], [0, 4450], [-1150, 4450],
            [-1150, 2700], [-1800, 2700], [-1800, 1200], [-120, 1200], [-120, 0],
          ]),
        },
        { id: "r-bal", roomName: "阳台", roomType: "balcony", roomContour: loop([[0, -1220], [3160, -1220], [3160, -120], [0, -120]]) },
        { id: "r-kit", roomName: "厨房", roomType: "kitchen", roomContour: loop([[0, 5570], [1740, 5570], [1740, 8100], [0, 8100]]) },
        { id: "r-bath", roomName: "卫生间", roomType: "bathroom", roomContour: loop([[-1800, -1220], [-120, -1220], [-120, 1200], [-1800, 1200]]) },
        { id: "r-bed1", roomName: "次卧1", roomType: "bedroom", roomContour: loop([[-3800, 4450], [0, 4450], [0, 7200], [-3800, 7200]]) },
        { id: "r-bed2", roomName: "次卧2", roomType: "bedroom", roomContour: loop([[-3800, 2700], [-1000, 2700], [-1000, 4450], [-3800, 4450]]) },
        { id: "r-master", roomName: "主卧", roomType: "bedroom", roomContour: loop([[-4400, -1220], [-1800, -1220], [-1800, 2700], [-4400, 2700]]) },
      ],
      walls: [
        wall("w-east", [3280, -1340], [3280, 7240], 240, true),
        wall("w-north-entry", [1740, 7240], [3280, 7240], 240, true),
        wall("w-bal-mid", [-120, -120], [3280, -120], 240, true),
        wall("w-bal-south", [-120, -1340], [3280, -1340], 240, true),
        wall("w-bal-west", [-120, -1340], [-120, -120], 240, true),
        wall("w-ld-west-solid", [-120, -120], [-120, 1200], 240, true),
        wall("w-ld-west-top", [-120, 1200], [-120, 2700], 120, false),
        wall("w-kit-south", [-60, 5570], [1800, 5570], 120, false),
        wall("w-kit-east", [1740, 5510], [1740, 8220], 120, false),
        wall("w-kit-north", [-120, 8220], [1800, 8220], 240, true),
        wall("w-kit-west", [-120, 4450], [-120, 8220], 240, true),
        wall("w-bed1-s", [-3920, 4450], [-1150, 4450], 120, false),
        wall("w-hall-n", [-1150, 4450], [-120, 4450], 120, false),
        wall("w-bed2-e", [-1150, 2700], [-1150, 4450], 120, false),
        wall("w-bed2-s", [-3920, 2700], [-1150, 2700], 240, true),
        wall("w-bath-n", [-1860, 1200], [-120, 1200], 120, false),
        wall("w-bath-w", [-1860, -1340], [-1860, 2700], 120, false),
        wall("w-bath-s", [-1860, -1340], [-120, -1340], 240, true),
        wall("w-master-w", [-4520, -1340], [-4520, 2700], 240, true),
        wall("w-master-s", [-4520, -1340], [-1860, -1340], 240, true),
        wall("w-master-n", [-4520, 2700], [-1860, 2700], 240, true),
        wall("w-bed-w", [-3920, 2700], [-3920, 7320], 240, true),
        wall("w-bed-n", [-3920, 7320], [-120, 7320], 240, true),
      ],
      openings: [
        opening("o-entry", "door", [1950, 7240], [2950, 7240], 0, 2100),
        opening("o-kit-slide", "sliding_door", [60, 5570], [1640, 5570], 0, 2100),
        opening("o-bal-slide", "sliding_door", [200, -120], [2960, -120], 0, 2100),
        opening("o-bal-s", "window", [300, -1340], [2860, -1340], 300, 2200),
        opening("o-bath-door", "door", [-1750, 1200], [-950, 1200], 0, 2100),
        opening("o-master-door", "door", [-1860, 1720], [-1860, 2550], 0, 2100),
        opening("o-bed1-door", "door", [-1060, 4450], [-200, 4450], 0, 2100),
        opening("o-bed2-door", "door", [-1150, 2850], [-1150, 3700], 0, 2100),
      ],
      element_mesh_summary: [],
    } as unknown as Snapshot;

    const { kitchen, balcony, byCategory, result } = solveLivingDining(snap);
    const sofa = byCategory("sofa")!;
    const tv = byCategory("tv-cabinet")!;
    const coffee = byCategory("coffee-table")!;
    const dining = byCategory("dining-set")!;

    expect(dining).toBeDefined();
    expect(dining.width).toBe(1600);
    expect(sofa).toBeDefined();
    expect(sofa.width).toBeGreaterThanOrEqual(2000);
    expect(tv).toBeDefined();
    expect(tv.width).toBe(1800);
    expect(coffee).toBeDefined();
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));
    expect(result.circulation.passed).toBe(true);
    expect(result.grade).not.toBe("需调整");
  });

  it("filters circulation-blocking foyer dining candidates and preserves compact TV tiers after collinear wall merging", () => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000311",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000312",
      rooms: [
        { id: "r-master", roomName: "主卧", roomType: "bedroom", roomContour: loop([[0, 0], [3600, 0], [3600, 4200], [0, 4200]]) },
        {
          id: "r-ld",
          roomName: "客餐厅",
          roomType: "living_dining",
          roomContour: loop([[3600, 0], [7200, 0], [7200, 8400], [4500, 8400], [4500, 5400], [0, 5400], [0, 4200], [3600, 4200]]),
        },
        { id: "r-bed2", roomName: "次卧", roomType: "bedroom", roomContour: loop([[7200, 0], [10200, 0], [10200, 3600], [7200, 3600]]) },
        { id: "r-study", roomName: "书房", roomType: "study", roomContour: loop([[0, 5400], [2700, 5400], [2700, 8400], [0, 8400]]) },
        { id: "r-bath", roomName: "卫生间", roomType: "bathroom", roomContour: loop([[2700, 5400], [4500, 5400], [4500, 8400], [2700, 8400]]) },
        { id: "r-kit", roomName: "厨房", roomType: "kitchen", roomContour: loop([[7200, 3600], [10200, 3600], [10200, 6400], [7200, 6400]]) },
        { id: "r-bal", roomName: "阳台", roomType: "balcony", roomContour: loop([[3600, -1500], [7200, -1500], [7200, 0], [3600, 0]]) },
      ],
      walls: [
        wall("w-s-w", [0, 0], [3600, 0], 240, true),
        wall("w-s-m", [3600, 0], [7200, 0], 240, true),
        wall("w-s-e", [7200, 0], [10200, 0], 240, true),
        wall("w-bal-w", [3600, -1500], [3600, 0], 240, true),
        wall("w-bal-e", [7200, -1500], [7200, 0], 240, true),
        wall("w-bal-s", [3600, -1500], [7200, -1500], 240, true),
        wall("w-w-1", [0, 0], [0, 4200], 240, true),
        wall("w-w-2", [0, 4200], [0, 5400], 240, true),
        wall("w-w-3", [0, 5400], [0, 8400], 240, true),
        wall("w-n-1", [0, 8400], [2700, 8400], 240, true),
        wall("w-n-2", [2700, 8400], [4500, 8400], 240, true),
        wall("w-n-3", [4500, 8400], [7200, 8400], 240, true),
        wall("w-e-1", [10200, 0], [10200, 3600], 240, true),
        wall("w-e-2", [10200, 3600], [10200, 6400], 240, true),
        wall("w-kit-n", [7200, 6400], [10200, 6400], 240, true),
        wall("w-foyer-e", [7200, 6400], [7200, 8400], 240, true),
        wall("w-ld-w", [3600, 0], [3600, 4200], 120, false),
        wall("w-ld-e1", [7200, 0], [7200, 3600], 120, false),
        wall("w-ld-e2", [7200, 3600], [7200, 6400], 120, false),
        wall("w-master-n", [0, 4200], [3600, 4200], 120, false),
        wall("w-corr-n1", [0, 5400], [2700, 5400], 120, false),
        wall("w-corr-n2", [2700, 5400], [4500, 5400], 120, false),
        wall("w-bath-w", [2700, 5400], [2700, 8400], 120, false),
        wall("w-bath-e", [4500, 5400], [4500, 8400], 120, false),
        wall("w-kit-s", [7200, 3600], [10200, 3600], 120, false),
      ],
      openings: [
        opening("o-bal-slide", "sliding_door", [4000, 0], [6800, 0], 0, 2100),
        opening("o-kit-slide", "sliding_door", [7200, 4300], [7200, 5700], 0, 2100),
        opening("o-master-d", "door", [2600, 4200], [3400, 4200], 0, 2100),
        opening("o-bed2-d", "door", [7200, 2650], [7200, 3450], 0, 2100),
        opening("o-study-d", "door", [1700, 5400], [2500, 5400], 0, 2100),
        opening("o-bath-d", "door", [2950, 5400], [3650, 5400], 0, 2100),
        opening("o-entry", "door", [6000, 8400], [6950, 8400], 0, 2100),
        opening("o-bal-w", "window", [3900, -1500], [6900, -1500], 300, 2200),
      ],
      element_mesh_summary: [],
    } as unknown as Snapshot;

    const { kitchen, balcony, byCategory, result } = solveLivingDining(snap);
    const sofa = byCategory("sofa")!;
    const tv = byCategory("tv-cabinet")!;
    const coffee = byCategory("coffee-table")!;
    const dining = byCategory("dining-set")!;

    expect(dining).toBeDefined();
    expect(sofa).toBeDefined();
    expect(tv).toBeDefined();
    expect(coffee).toBeDefined();
    expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
    expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));
    expect(result.circulation.passed).toBe(true);
    expect(result.grade).not.toBe("需调整");
  });

  it.each([3491, 3511, 3541])(
    "places dining-set flush inside the kitchen-south corner alcove across grid phases (width %i mm)",
    (hallWidth) => {
      const shift = hallWidth - 3511;
      const sx = (x: number) => (x >= 3500 ? x + shift : x);
      const pt = (x: number, y: number): [number, number] => [sx(x), y];
      const snap: Snapshot = {
        id: "00000000-0000-4000-8000-000000000401",
        floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000402",
        rooms: [
          {
            id: "r-ld",
            roomName: "客餐厅",
            roomType: "living_dining",
            roomContour: loop([
              pt(0, 0), pt(3511, 0), pt(3511, 2680), pt(5530, 2680), pt(5530, 5200),
              pt(3751, 5200), pt(3751, 4160), pt(3511, 4160), pt(3511, 6000),
              pt(1629, 6000), pt(1629, 8415), pt(0, 8415),
            ]),
          },
          { id: "r-bal", roomName: "阳台", roomType: "balcony", roomContour: loop([pt(0, -1365), pt(3511, -1365), pt(3511, -120), pt(0, -120)]) },
          { id: "r-kit", roomName: "厨房", roomType: "kitchen", roomContour: loop([pt(1749, 6120), pt(3511, 6120), pt(3511, 9000), pt(1749, 9000)]) },
          { id: "r-bath", roomName: "卫生间", roomType: "bathroom", roomContour: loop([pt(3751, 5320), pt(5530, 5320), pt(5530, 7200), pt(3751, 7200)]) },
          { id: "r-bed1", roomName: "卧室1", roomType: "bedroom", roomContour: loop([pt(5650, 4326), pt(8235, 4326), pt(8235, 7200), pt(5650, 7200)]) },
          { id: "r-bed2", roomName: "卧室2", roomType: "bedroom", roomContour: loop([pt(5650, 1540), pt(8235, 1540), pt(8235, 4206), pt(5650, 4206)]) },
          { id: "r-master", roomName: "主卧", roomType: "bedroom", roomContour: loop([pt(3751, -900), pt(6936, -900), pt(6936, 2680), pt(3751, 2680)]) },
        ],
        walls: [
          wall("w-west", pt(-120, -1485), pt(-120, 8535), 240, true),
          wall("w-entry-n", pt(-120, 8535), pt(1689, 8535), 240, true),
          wall("w-kit-w", pt(1689, 6060), pt(1689, 9120), 120, false),
          wall("w-kit-s", pt(1689, 6060), pt(3631, 6060), 120, false),
          wall("w-kit-n", pt(1689, 9120), pt(3631, 9120), 240, true),
          wall("w-kit-e", pt(3631, 6060), pt(3631, 9120), 240, true),
          wall("w-alcove-e", pt(3631, 4100), pt(3631, 6060), 240, true),
          wall("w-stub", pt(3631, 4100), pt(4200, 4100), 120, false),
          wall("w-tv", pt(3631, -1485), pt(3631, 2740), 240, true),
          wall("w-bal-m", pt(-120, -120), pt(3631, -120), 240, true),
          wall("w-bal-s", pt(-120, -1485), pt(3631, -1485), 240, true),
          wall("w-master-n", pt(3631, 2740), pt(5590, 2740), 120, false),
          wall("w-master-s", pt(3631, -1020), pt(7056, -1020), 240, true),
          wall("w-master-e", pt(7056, -1020), pt(7056, 1540), 240, true),
          wall("w-bath-n", pt(3631, 7320), pt(5590, 7320), 240, true),
          wall("w-bath-s", pt(3631, 5260), pt(5590, 5260), 120, false),
          wall("w-bath-e", pt(5590, 5260), pt(5590, 7320), 120, false),
          wall("w-hall-e1", pt(5590, 4266), pt(5590, 5260), 120, false),
          wall("w-hall-e2", pt(5590, 2740), pt(5590, 4266), 120, false),
          wall("w-bed1-n", pt(5590, 7320), pt(8355, 7320), 240, true),
          wall("w-bed1-e", pt(8355, 4266), pt(8355, 7320), 240, true),
          wall("w-bed-mid", pt(5590, 4266), pt(8355, 4266), 120, false),
          wall("w-bed2-e", pt(8355, 1480), pt(8355, 4266), 240, true),
          wall("w-bed2-s", pt(5590, 1480), pt(8355, 1480), 240, true),
          wall("w-bed2-w", pt(5590, 1480), pt(5590, 2740), 120, false),
        ],
        openings: [
          opening("o-entry", "door", pt(750, 8535), pt(1600, 8535), 0, 2100),
          opening("o-kit-slide", "sliding_door", pt(1689, 6200), pt(1689, 8350), 0, 2100),
          opening("o-bal-slide", "sliding_door", pt(150, -120), pt(3361, -120), 0, 2100),
          opening("o-bal-w", "window", pt(200, -1485), pt(3311, -1485), 300, 2200),
          opening("o-bath-d", "door", pt(4500, 5260), pt(5300, 5260), 0, 2100),
          opening("o-bed1-d", "door", pt(5590, 4350), pt(5590, 5150), 0, 2100),
          opening("o-bed2-d", "door", pt(5590, 3300), pt(5590, 4100), 0, 2100),
          opening("o-master-d", "door", pt(3900, 2740), pt(4750, 2740), 0, 2100),
          opening("o-master-w", "window", pt(4200, -1020), pt(6500, -1020), 300, 2200),
        ],
        element_mesh_summary: [],
      } as unknown as Snapshot;

      const { laid, kitchen, balcony, byCategory, result } = solveLivingDining(snap);
      const sofa = byCategory("sofa")!;
      const tv = byCategory("tv-cabinet")!;
      const coffee = byCategory("coffee-table")!;
      const dining = byCategory("dining-set")!;

      expect(dining).toBeDefined();
      expect(dining.width).toBe(1600);
      // 餐桌应紧贴厨房南墙缩进东侧凹位（跨不同 100 mm 网格相位保持一致），让出西侧入户直行通道。
      expect(dining.x).toBeGreaterThan(1950);
      expect(dining.y).toBeGreaterThan(4900);
      expect(sofa.width).toBe(2400);
      expect(tv.width).toBe(1800);
      expect(coffee).toBeDefined();
      expect(distance(dining, kitchen.room.anchor)).toBeLessThan(distance(sofa, kitchen.room.anchor));
      expect(distance(sofa, balcony.room.anchor)).toBeLessThan(distance(dining, balcony.room.anchor));
      expect(result.circulation.passed).toBe(true);
      expect(laid.house.passed).toBe(true);
      expect(result.grade).toBe("完整");
    },
  );

  it("bridges walls terminating on structural pillars to close and furnish a living_dining room", () => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000501",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000502",
      rooms: [
        {
          id: "r-ld",
          roomName: "客餐厅",
          roomType: "living_dining",
          roomContour: loop([[0, 0], [3600, 0], [3600, 6200], [0, 6200]]),
        },
        {
          id: "r-kit",
          roomName: "厨房",
          roomType: "kitchen",
          roomContour: loop([[1700, -2100], [3600, -2100], [3600, -120], [1700, -120]]),
        },
      ],
      walls: [
        // 西墙与南入户墙在左下角承重柱（x∈[-240,500], y∈[-240,400]）表面断开，中心线间距 > 600 mm。
        wall("w-west", [-120, 400], [-120, 6320], 240, true),
        wall("w-north", [-120, 6320], [3720, 6320], 240, true),
        // 东墙在右侧承重柱（x∈[3500,4100], y∈[2400,3100]）处断开，中心线间距 700 mm。
        wall("w-east-top", [3720, 3100], [3720, 6320], 240, true),
        wall("w-east-bot", [3720, -2220], [3720, 2400], 240, true),
        wall("w-entry", [500, -120], [1700, -120], 240, true),
        wall("w-kit-n", [1700, -120], [3720, -120], 120, false),
        wall("w-kit-w", [1700, -2220], [1700, -120], 120, false),
        wall("w-kit-s", [1700, -2220], [3720, -2220], 240, true),
      ],
      openings: [
        opening("o-entry", "door", [650, -120], [1550, -120], 0, 2100),
        opening("o-kit", "sliding_door", [2000, -120], [3300, -120], 0, 2100),
        opening("o-north-win", "window", [600, 6320], [3000, 6320], 900, 2200),
      ],
      element_mesh_summary: [
        { id: "p-sw", kind: "pillar", geomLoop2d: loop([[-240, -240], [500, -240], [500, 400], [-240, 400]]) },
        { id: "p-e", kind: "pillar", geomLoop2d: loop([[3500, 2400], [4100, 2400], [4100, 3100], [3500, 3100]]) },
      ],
    } as unknown as Snapshot;

    const imported = importStructure(snap, "plan-pillar-bridge", "承重柱闭合客餐厅");
    expect(imported.issues.filter((i) => i.code === "room_missing")).toHaveLength(0);

    const laid = defaultLayout(withoutFurniture(imported.document));
    const rs = regions(laid.document);
    const ld = rs.find((r) => r.room.type === "living_dining");
    expect(ld).toBeDefined();
    const items = Object.values(laid.document.furniture).filter((f) => contains(ld!.polygon, f));
    expect(items.some((f) => f.categoryId === "sofa")).toBe(true);
    expect(items.some((f) => f.categoryId === "dining-set")).toBe(true);
    expect(items.some((f) => f.categoryId === "coffee-table")).toBe(true);
    expect(laid.results.find((r) => r.roomId === ld!.id)!.circulation.passed).toBe(true);
  });

  it("does not split an already-closed room when an interior dangling wall touches a corner pillar", () => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000511",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000512",
      rooms: [
        {
          id: "r-bed",
          roomName: "卧室",
          roomType: "bedroom",
          roomContour: loop([[0, 0], [3600, 0], [3600, 3400], [0, 3400]]),
        },
      ],
      walls: [
        wall("w-s", [-120, -120], [3720, -120], 240, true),
        wall("w-e", [3720, -120], [3720, 3520], 240, true),
        wall("w-n", [-120, 3520], [3720, 3520], 240, true),
        wall("w-w", [-120, -120], [-120, 3520], 240, true),
        // 室内飘窗边梁/矮墙止步于左上承重柱，不应把已闭合卧室拆成两个房间。
        wall("w-bay", [400, -120], [400, 3000], 120, false),
      ],
      openings: [
        opening("o-door", "door", [2400, -120], [3300, -120], 0, 2100),
      ],
      element_mesh_summary: [
        { id: "p-nw", kind: "pillar", geomLoop2d: loop([[-240, 3000], [500, 3000], [500, 3640], [-240, 3640]]) },
      ],
    } as unknown as Snapshot;

    const imported = importStructure(snap, "plan-pillar-no-split", "已闭合房间不拆分");
    expect(regions(imported.document)).toHaveLength(1);
  });

  it("splits a dry-wet separated bathroom pair into outer washbasin and inner toilet + enclosed shower", () => {
    const snap: Snapshot = {
      id: "00000000-0000-4000-8000-000000000601",
      floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000602",
      rooms: [
        { id: "r-wet", roomName: "卫生间", roomType: "bathroom", roomContour: loop([[0, 0], [1800, 0], [1800, 1600], [0, 1600]]) },
        { id: "r-dry", roomName: "卫生间", roomType: "bathroom", roomContour: loop([[1920, 0], [2920, 0], [2920, 1600], [1920, 1600]]) },
        { id: "r-hall", roomName: "客餐厅", roomType: "living_dining", roomContour: loop([[3040, 0], [6640, 0], [6640, 5000], [3040, 5000]]) },
      ],
      walls: [
        wall("w-s", [-120, -120], [6760, -120], 240, true),
        wall("w-w", [-120, -120], [-120, 1720], 240, true),
        wall("w-n1", [-120, 1720], [3040, 1720], 240, true),
        wall("w-mid", [1860, -120], [1860, 1720], 120, false),
        wall("w-dry-e", [2980, -120], [2980, 5120], 120, false),
        wall("w-hall-n", [2980, 5120], [6760, 5120], 240, true),
        wall("w-hall-e", [6760, -120], [6760, 5120], 240, true),
      ],
      openings: [
        opening("o-wet-door", "door", [1860, 750], [1860, 1500], 0, 2100),
        opening("o-dry-open", "opening", [2980, 750], [2980, 1550], 0, 2100),
        opening("o-entry", "door", [5400, 5120], [6300, 5120], 0, 2100),
        opening("o-wet-win", "window", [-120, 500], [-120, 1200], 900, 2200),
      ],
      element_mesh_summary: [],
    } as unknown as Snapshot;

    const doc = withoutFurniture(importStructure(snap, "plan-dry-wet", "干湿分离卫生间").document);
    const laid = defaultLayout(doc);
    const rs = regions(laid.document);
    const baths = rs.filter((r) => r.room.type === "bathroom").sort((a, b) => area(a.polygon) - area(b.polygon));
    expect(baths).toHaveLength(2);
    const [dry, wet] = baths;
    const dryItems = Object.values(laid.document.furniture).filter((f) => contains(dry.polygon, f));
    const wetItems = Object.values(laid.document.furniture).filter((f) => contains(wet.polygon, f));

    expect(dryItems.some((f) => f.categoryId === "washbasin")).toBe(true);
    expect(dryItems.some((f) => f.categoryId === "toilet" || f.categoryId === "shower")).toBe(false);
    expect(laid.results.find((r) => r.roomId === dry.id)!.reasons.some((s) => s.includes("马桶") || s.includes("淋浴"))).toBe(false);

    expect(wetItems.some((f) => f.categoryId === "toilet")).toBe(true);
    expect(wetItems.some((f) => f.categoryId === "shower" && f.presetId === "shower-1")).toBe(true);
    expect(wetItems.some((f) => f.categoryId === "washbasin")).toBe(false);
    expect(laid.results.find((r) => r.roomId === wet.id)!.circulation.passed).toBe(true);
  });
});
