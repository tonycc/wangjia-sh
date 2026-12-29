import { describe, expect, it } from "vitest";
import { emptyDocument, type Document } from "./index";
import { recommendRoomCameras } from "./render-cameras";

function makeDoc(): Document {
  const doc = emptyDocument("test-plan", "snap-1", "测试户型");
  doc.nodes = {
    n1: { x: 0, y: 0 },
    n2: { x: 7000, y: 0 },
    n3: { x: 7000, y: 4500 },
    n4: { x: 0, y: 4500 },
    n5: { x: 10500, y: 0 },
    n6: { x: 10500, y: 4500 },
  };
  const wall = { thickness: 120, bottom: 0, top: 2800, structure: "load_bearing" as const };
  doc.walls = {
    w1: { ...wall, a: "n1", b: "n2" },
    w2: { ...wall, a: "n2", b: "n3" },
    w3: { ...wall, a: "n3", b: "n4" },
    w4: { ...wall, a: "n4", b: "n1" },
    w5: { ...wall, a: "n2", b: "n5" },
    w6: { ...wall, a: "n5", b: "n6" },
    w7: { ...wall, a: "n6", b: "n3" },
  };
  doc.rooms = {
    "r-ld": {
      type: "living_dining",
      name: "客餐厅",
      floorMaterialId: "oak",
      floorElevation: 0,
      ceilingHeight: 2800,
      anchor: { x: 3500, y: 2250 },
    },
    "r-bed": {
      type: "master_bedroom",
      name: "主卧",
      floorMaterialId: "oak",
      floorElevation: 0,
      ceilingHeight: 2800,
      anchor: { x: 8750, y: 2250 },
    },
  };
  doc.furniture = {
    f1: {
      categoryId: "sofa",
      presetId: "default",
      x: 1800,
      y: 1200,
      width: 2400,
      depth: 950,
      height: 850,
      rotation: 0,
      locked: false,
      origin: "user",
    },
    f2: {
      categoryId: "dining-set",
      presetId: "default",
      x: 5400,
      y: 3100,
      width: 1600,
      depth: 1800,
      height: 850,
      rotation: 0,
      locked: false,
      origin: "user",
    },
    f3: {
      categoryId: "bed",
      presetId: "default",
      x: 8800,
      y: 2200,
      width: 1800,
      depth: 2000,
      height: 900,
      rotation: 0,
      locked: false,
      origin: "user",
    },
  };
  return doc;
}

describe("recommendRoomCameras", () => {
  it("splits living_dining into living and dining 4:3 presets and keeps single preset for bedroom", () => {
    const presets = recommendRoomCameras(makeDoc());
    const ldPresets = presets.filter((p) => p.roomType === "living_dining");
    const bedPresets = presets.filter((p) => p.roomType === "master_bedroom");

    expect(ldPresets.map((p) => p.focalZone)).toEqual(["living", "dining"]);
    expect(ldPresets[0].label).toContain("看客厅");
    expect(ldPresets[1].label).toContain("看餐厅");
    expect(bedPresets).toHaveLength(1);
    expect(bedPresets[0].focalZone).toBe("default");

    for (const preset of presets) {
      expect(preset.aspect).toBeCloseTo(4 / 3, 5);
      expect(preset.fovV).toBe(68);
      expect(preset.eye.y).toBeCloseTo(1.35, 2);
      expect(preset.target.y).toBeCloseTo(0.88, 2);
    }
  });

  it("uses wider compact FOV for narrow balconies and frames across the room rather than one appliance", () => {
    const doc = emptyDocument("test-balcony", "snap-2", "阳台测试");
    doc.nodes = {
      n1: { x: 0, y: 0 },
      n2: { x: 3200, y: 0 },
      n3: { x: 3200, y: 1250 },
      n4: { x: 0, y: 1250 },
    };
    const wall = { thickness: 120, bottom: 0, top: 2800, structure: "load_bearing" as const };
    doc.walls = {
      w1: { ...wall, a: "n1", b: "n2" },
      w2: { ...wall, a: "n2", b: "n3" },
      w3: { ...wall, a: "n3", b: "n4" },
      w4: { ...wall, a: "n4", b: "n1" },
    };
    doc.rooms = {
      "r-bal": {
        type: "balcony",
        name: "阳台",
        floorMaterialId: "tile",
        floorElevation: 0,
        ceilingHeight: 2800,
        anchor: { x: 1600, y: 625 },
      },
    };
    doc.furniture = {
      f1: {
        categoryId: "washing-machine",
        presetId: "default",
        x: 400,
        y: 625,
        width: 600,
        depth: 600,
        height: 850,
        rotation: 0,
        locked: false,
        origin: "user",
      },
    };
    const presets = recommendRoomCameras(doc);
    expect(presets).toHaveLength(1);
    expect(presets[0].fovV).toBe(72);
    // 视线应覆盖较长对角线，避免被推在设备面前贴脸
    const dist = Math.hypot(presets[0].eye.x - presets[0].target.x, presets[0].eye.z - presets[0].target.z);
    expect(dist).toBeGreaterThan(1.2);
  });

  it("filters presets when roomId is provided", () => {
    const all = recommendRoomCameras(makeDoc());
    const bedRoomId = all.find((p) => p.roomType === "master_bedroom")!.roomId;
    const onlyBed = recommendRoomCameras(makeDoc(), bedRoomId);
    expect(onlyBed).toHaveLength(1);
    expect(onlyBed[0].roomId).toBe(bedRoomId);
  });
});
