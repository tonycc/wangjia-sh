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
});
