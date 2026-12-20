import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { catalogData } from "@tonycc/plan-editor";
import { MM_TO_M, type FurnitureNode3D } from "./planScene3d";
import {
  PROCEDURAL_FURNITURE_3D_CATALOG,
  PROCEDURAL_PRESET_PREFIX,
  createProceduralFurniture3D,
  resolveProceduralModelKey,
} from "./planScene3dFurniture";

function makeNode(overrides: Partial<FurnitureNode3D> = {}): FurnitureNode3D {
  return {
    id: "furn-test-1",
    categoryId: "sofa",
    presetId: "",
    label: "三人沙发",
    modelGlbUrl: undefined,
    position: { x: 0, y: 0, z: 0 },
    rotationY: 0,
    width: 2.2,
    depth: 0.9,
    height: 0.85,
    color: 0xbda789,
    isOutside: false,
    isWallMounted: false,
    ...overrides,
  };
}

function countMeshes(root: THREE.Object3D): number {
  let count = 0;
  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) count += 1;
  });
  return count;
}

function measure(node: FurnitureNode3D): THREE.Vector3 {
  const group = createProceduralFurniture3D(node);
  group.updateMatrixWorld(true);
  return new THREE.Box3().setFromObject(group).getSize(new THREE.Vector3());
}

describe("planScene3dFurniture (60 procedural 3D models)", () => {
  it("contains all 60 floorplan-3d furniture models across 6 groups", () => {
    expect(PROCEDURAL_FURNITURE_3D_CATALOG).toHaveLength(60);

    const keys = new Set(PROCEDURAL_FURNITURE_3D_CATALOG.map((item) => item.key));
    const presetIds = new Set(PROCEDURAL_FURNITURE_3D_CATALOG.map((item) => item.presetId));
    expect(keys.size).toBe(60);
    expect(presetIds.size).toBe(60);

    for (const item of PROCEDURAL_FURNITURE_3D_CATALOG) {
      expect(item.presetId.startsWith(PROCEDURAL_PRESET_PREFIX)).toBe(true);
      expect(item.widthMm).toBeGreaterThan(0);
      expect(item.depthMm).toBeGreaterThan(0);
      expect(item.heightMm).toBeGreaterThan(0);
    }

    const groupCounts: Record<string, number> = {};
    for (const item of PROCEDURAL_FURNITURE_3D_CATALOG) {
      groupCounts[item.group] = (groupCounts[item.group] ?? 0) + 1;
    }
    expect(groupCounts).toEqual({
      卧室: 12,
      客厅: 14,
      餐厨: 11,
      卫浴: 8,
      家电: 9,
      "书房 · 休闲": 6,
    });
  });

  it("builds a multi-mesh 3D group with finite bounds for every one of the 60 models", () => {
    for (const entry of PROCEDURAL_FURNITURE_3D_CATALOG) {
      const node = makeNode({
        id: `test-${entry.key}`,
        categoryId: entry.semanticCategory,
        presetId: entry.presetId,
        label: entry.name,
        width: entry.widthMm * MM_TO_M,
        depth: entry.depthMm * MM_TO_M,
        height: entry.heightMm * MM_TO_M,
        color: entry.color,
        isWallMounted: entry.semanticCategory.startsWith("wall-"),
      });

      expect(resolveProceduralModelKey(node)).toBe(entry.key);

      const group = createProceduralFurniture3D(node);
      expect(group).toBeInstanceOf(THREE.Group);
      expect(countMeshes(group)).toBeGreaterThanOrEqual(2);

      let taggedMeshes = 0;
      group.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
          expect(obj.userData.furnitureId).toBe(node.id);
          taggedMeshes += 1;
        }
      });
      expect(taggedMeshes).toBeGreaterThanOrEqual(2);

      group.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(group);
      const size = box.getSize(new THREE.Vector3());
      expect(Number.isFinite(size.x) && size.x > 0).toBe(true);
      expect(Number.isFinite(size.y) && size.y > 0).toBe(true);
      expect(Number.isFinite(size.z) && size.z > 0).toBe(true);
    }
  });

  it("builds detailed multi-mesh 3D models for all builtin plan-editor categories without box fallback", () => {
    const entries = Object.entries(catalogData.categories);
    expect(entries.length).toBeGreaterThanOrEqual(35);

    for (const [categoryId, category] of entries) {
      const [widthMm = 800, depthMm = 600, heightMm = 800] = category.sizes[0] ?? [];
      const node = makeNode({
        id: `cat-${categoryId}`,
        categoryId,
        presetId: "",
        label: category.label,
        width: widthMm * MM_TO_M,
        depth: depthMm * MM_TO_M,
        height: heightMm * MM_TO_M,
        isWallMounted: categoryId.startsWith("wall-"),
      });

      const group = createProceduralFurniture3D(node);
      expect(countMeshes(group)).toBeGreaterThanOrEqual(2);
    }
  });

  it("resolves specific floorplan-3d models from Chinese labels within allowed categories", () => {
    const cases: [Partial<FurnitureNode3D>, string][] = [
      [{ categoryId: "sofa", label: "转角沙发" }, "sofa-corner"],
      [{ categoryId: "shower", label: "浴缸" }, "bathtub"],
      [{ categoryId: "soft-decor", label: "立式钢琴" }, "piano"],
      [{ categoryId: "soft-decor", label: "跑步机" }, "treadmill"],
      [{ categoryId: "vanity", label: "双盆浴室柜" }, "vanity-double"],
      [{ categoryId: "refrigerator", label: "对开门冰箱" }, "fridge-french"],
      [{ categoryId: "wall-shelf", label: "挂机空调", isWallMounted: true }, "wall-ac"],
      [{ categoryId: "soft-decor", label: "落地灯" }, "floor-lamp"],
      [{ categoryId: "soft-decor", label: "大绿植" }, "plant-large"],
      [{ categoryId: "kitchen-cabinet", label: "岛台" }, "kitchen-island"],
      [{ categoryId: "kids-bed", label: "婴儿床", width: 1.25, depth: 0.7 }, "crib"],
      [{ categoryId: "soft-decor", label: "飘窗垫" }, "bay-cushion"],
      [{ categoryId: "washing-machine", label: "烘干机" }, "dryer"],
      [{ categoryId: "soft-decor", label: "空气净化器" }, "air-purifier"],
      [{ categoryId: "kitchen-cabinet", label: "蒸烤箱高柜" }, "oven-tower"],
      [{ categoryId: "chair", label: "吧椅" }, "bar-stool"],
    ];

    for (const [overrides, expectedKey] of cases) {
      expect(resolveProceduralModelKey(makeNode(overrides))).toBe(expectedKey);
    }
  });

  it("does not allow label keywords to override categoryId or wall-mounted type", () => {
    expect(
      resolveProceduralModelKey(makeNode({ categoryId: "tv-cabinet", label: "65寸电视柜", width: 2.0, depth: 0.4, height: 0.45 })),
    ).toBe("tv-cabinet");
    expect(
      resolveProceduralModelKey(makeNode({ categoryId: "nightstand", label: "1.8米床床头柜", width: 0.5, depth: 0.4, height: 0.5 })),
    ).toBe("nightstand");
    expect(
      resolveProceduralModelKey(makeNode({ categoryId: "wall-art", label: "绿植装饰画", width: 0.8, depth: 0.04, height: 0.6, isWallMounted: true })),
    ).toBe("wall-art");
    expect(
      resolveProceduralModelKey(makeNode({ categoryId: "curtain", label: "飘窗窗帘", width: 2.0, depth: 0.12, height: 2.4 })),
    ).toBe("curtain");
    expect(
      resolveProceduralModelKey(makeNode({ categoryId: "soft-decor", label: "绿植挂件", isWallMounted: true })),
    ).toBe("wall-shelf");
  });

  it("distinguishes kids-bed by size and restricts crib keyword to 婴儿床", () => {
    expect(
      resolveProceduralModelKey(
        makeNode({ categoryId: "kids-bed", label: "儿童床", width: 1.2, depth: 2.0, height: 0.9 }),
      ),
    ).toBe("bed-single");
    expect(
      resolveProceduralModelKey(
        makeNode({ categoryId: "kids-bed", label: "儿童床", width: 1.25, depth: 0.7, height: 0.9 }),
      ),
    ).toBe("crib");
    expect(
      resolveProceduralModelKey(
        makeNode({ categoryId: "kids-bed", label: "婴儿床", width: 1.25, depth: 0.7, height: 0.9 }),
      ),
    ).toBe("crib");
  });

  it("places all corner-sofa legs strictly under the main seat and chaise footprints", () => {
    const w = 2.8;
    const d = 1.7;
    const group = createProceduralFurniture3D(
      makeNode({
        categoryId: "sofa",
        presetId: "fp3d:sofa-corner",
        label: "转角沙发",
        width: w,
        depth: d,
        height: 0.85,
      }),
    );

    const mainD = Math.min(0.95, d * 0.56);
    const mainZMin = d / 2 - mainD;
    const mainZMax = d / 2;
    const chaiseW = Math.min(1.0, w * 0.38);
    const chaiseXMin = w / 2 - chaiseW;
    const chaiseXMax = w / 2;

    const legMeshes: THREE.Mesh[] = [];
    group.traverse((obj) => {
      if (obj instanceof THREE.Mesh && obj.geometry instanceof THREE.CylinderGeometry && obj.position.y < 0.1) {
        legMeshes.push(obj);
      }
    });

    expect(legMeshes).toHaveLength(6);
    for (const leg of legMeshes) {
      const { x, z } = leg.position;
      const inMainSeat = x >= -w / 2 && x <= w / 2 && z >= mainZMin && z <= mainZMax;
      const inChaise = x >= chaiseXMin && x <= chaiseXMax && z >= -d / 2 && z <= d / 2;
      expect(inMainSeat || inChaise).toBe(true);
    }

    const chaiseFrontLegs = legMeshes.filter((leg) => leg.position.z < -d / 2 + 0.15);
    expect(chaiseFrontLegs).toHaveLength(2);
    for (const leg of chaiseFrontLegs) {
      expect(leg.position.x).toBeGreaterThan(chaiseXMin);
      expect(leg.position.x).toBeLessThan(chaiseXMax);
    }
  });

  it("respects actual item height for both low/standard beds and tall dressers", () => {
    const lowBedHeights = [0.3, 0.45];
    const standardBedHeights = [0.7, 1.0];
    const standardMeshCount = countMeshes(
      createProceduralFurniture3D(makeNode({ categoryId: "bed", label: "双人床", width: 1.8, depth: 2.0, height: 1.0 })),
    );

    for (const h of [...lowBedHeights, ...standardBedHeights]) {
      const bed = createProceduralFurniture3D(
        makeNode({ categoryId: "bed", label: "双人床", width: 1.8, depth: 2.0, height: h }),
      );
      bed.updateMatrixWorld(true);
      const maxY = new THREE.Box3().setFromObject(bed).max.y;
      expect(maxY).toBeCloseTo(h, 2);
      if (h < 0.6) {
        // 矮床省略床头板与软包靠垫
        expect(countMeshes(bed)).toBeLessThan(standardMeshCount);
      }
    }

    const dresserHeights = [0.54, 0.55, 0.75, 0.8, 1.0, 1.2, 1.4];
    const tableTops: number[] = [];
    const totalTops: number[] = [];
    for (const h of dresserHeights) {
      const dresser = createProceduralFurniture3D(
        makeNode({ categoryId: "dresser", label: "梳妆台", width: 1.0, depth: 0.45, height: h }),
      );
      dresser.updateMatrixWorld(true);
      const maxY = new THREE.Box3().setFromObject(dresser).max.y;
      totalTops.push(maxY);

      // 查找台面主体（宽度约等于 w 的圆角盒）顶部高度
      let tableTop = 0;
      dresser.traverse((obj) => {
        if (obj instanceof THREE.Mesh && !(obj.geometry instanceof THREE.CylinderGeometry)) {
          const b = new THREE.Box3().setFromObject(obj);
          const sz = b.getSize(new THREE.Vector3());
          if (sz.x > 0.95) {
            tableTop = Math.max(tableTop, b.max.y);
          }
        }
      });
      tableTops.push(tableTop);
    }

    // <= 0.8m（含内置 750mm / 800mm）：h 直接作为台面高度，镜子加在上方；540mm -> 550mm 平滑无突变
    expect(tableTops[0]).toBeCloseTo(0.54, 2);
    expect(tableTops[1]).toBeCloseTo(0.55, 2);
    expect(tableTops[2]).toBeCloseTo(0.75, 2);
    expect(tableTops[3]).toBeCloseTo(0.8, 2);
    expect(totalTops[2]).toBeGreaterThan(tableTops[2] + 0.2);

    // 全区间台面高度与总高均单调平滑递增，无突变下坠
    for (let i = 1; i < dresserHeights.length; i += 1) {
      expect(tableTops[i]).toBeGreaterThan(tableTops[i - 1]);
      expect(totalTops[i]).toBeGreaterThan(totalTops[i - 1]);
    }

    // 明显更高时（>= 1.2m）镜子计入总高 h，且高梳妆台台面随 h 升高，不再停在 0.78m
    expect(totalTops[5]).toBeCloseTo(1.2, 2);
    expect(totalTops[6]).toBeCloseTo(1.4, 2);
    expect(tableTops[6]).toBeGreaterThan(0.9);
  });

  it("uses a neutral shape for soft decor whose name does not identify the object", () => {
    const cases: [string, number, number, number][] = [
      ["软装摆件", 0.6, 0.6, 1.2],
      ["屏风", 1.5, 0.3, 1.8],
      ["收纳篮", 0.7, 0.4, 0.3],
    ];
    for (const [label, width, depth, height] of cases) {
      const node = makeNode({ categoryId: "soft-decor", label, width, depth, height });
      expect(resolveProceduralModelKey(node)).toBe("soft-decor");
      const size = measure(node);
      expect(size.x).toBeCloseTo(width, 2);
      expect(size.y).toBeCloseTo(height, 2);
      expect(size.z).toBeCloseTo(depth, 2);
    }
  });

  it("draws a round dining table only when the name says so", () => {
    for (const [label, width, depth] of [["餐桌", 0.8, 0.8], ["方形餐桌", 1.2, 1.2], ["方桌", 1.3, 1.2]] as const) {
      const node = makeNode({ categoryId: "dining-table", label, width, depth, height: 0.75 });
      expect(resolveProceduralModelKey(node)).toBe("dining-table");
      const size = measure(node);
      expect(size.x).toBeCloseTo(width, 2);
      expect(size.z).toBeCloseTo(depth, 2);
    }
    for (const label of ["圆桌", "圆餐桌", "圆形餐桌"]) {
      expect(resolveProceduralModelKey(makeNode({ categoryId: "dining-table", label, width: 1, depth: 1 }))).toBe("round-table");
    }
  });

  it("fills the footprint of elongated side tables and keeps square ones round", () => {
    for (const [width, depth] of [[1.2, 0.3], [0.3, 0.9], [0.5, 0.5]]) {
      const size = measure(makeNode({ categoryId: "side-table", label: "边几", width, depth, height: 0.6 }));
      expect(size.x).toBeCloseTo(width, 2);
      expect(size.z).toBeCloseTo(depth, 2);
    }
    expect(countMeshes(createProceduralFurniture3D(makeNode({ categoryId: "side-table", label: "边几", width: 0.5, depth: 0.5 })))).toBe(3);
  });

  it("keeps dining sets inside their footprint without overlapping chairs", () => {
    const sizes = [[1.6, 1.8], [0.9, 1.8], [2.2, 1.8], [1.8, 0.9], [1.2, 1.2], [0.8, 0.8], [1.32, 1.32], [3, 1.6]];
    for (const [width, depth] of sizes) {
      const node = makeNode({ categoryId: "dining-set", label: "餐桌椅组", width, depth, height: 0.85 });
      const group = createProceduralFurniture3D(node);
      group.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(group);
      expect(Math.max(box.max.x, -box.min.x)).toBeLessThanOrEqual(width / 2 + 0.001);
      expect(Math.max(box.max.z, -box.min.z)).toBeLessThanOrEqual(depth / 2 + 0.001);

      const chairs = group.children
        .filter((child) => child instanceof THREE.Group)
        .map((child) => new THREE.Box3().setFromObject(child));
      expect(chairs.length).toBeGreaterThanOrEqual(2);
      chairs.forEach((a, i) => chairs.slice(i + 1).forEach((b) => {
        const overlapX = Math.min(a.max.x, b.max.x) - Math.max(a.min.x, b.min.x);
        const overlapZ = Math.min(a.max.z, b.max.z) - Math.max(a.min.z, b.min.z);
        expect(Math.min(overlapX, overlapZ)).toBeLessThanOrEqual(0.001);
      }));
    }
  });

  it("keeps full multi-mesh geometry when item is outside bounds instead of reverting to a red box", () => {
    const inside = createProceduralFurniture3D(makeNode({ isOutside: false }));
    const outside = createProceduralFurniture3D(makeNode({ isOutside: true }));
    expect(countMeshes(outside)).toBe(countMeshes(inside));
    expect(countMeshes(outside)).toBeGreaterThanOrEqual(5);
  });
});
