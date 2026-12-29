import * as THREE from "three";
import { catalogData, diningSeats, furnitureStyles, isWallMounted, stylePresetId } from "@tonycc/plan-editor";
import { describe, expect, it } from "vitest";
import { MM_TO_M, type FurnitureNode3D, type Vec3 } from "./planScene3d";
import {
  PROCEDURAL_FURNITURE_3D_CATALOG,
  STYLE_MODEL_KEYS,
  createProceduralFurniture3D,
  mergeFurnitureMeshes,
  needsWallClear,
  resolveProceduralModelKey,
  shouldCastShadow,
  type ProceduralFurnitureOptions,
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

function bounds(node: FurnitureNode3D, options?: ProceduralFurnitureOptions): THREE.Box3 {
  const group = createProceduralFurniture3D(node, options);
  group.updateMatrixWorld(true);
  return new THREE.Box3().setFromObject(group);
}

function measure(node: FurnitureNode3D): THREE.Vector3 {
  return bounds(node).getSize(new THREE.Vector3());
}

describe("planScene3dFurniture (60 procedural 3D models)", () => {
  it("contains all 60 floorplan-3d furniture models across 6 groups", () => {
    expect(PROCEDURAL_FURNITURE_3D_CATALOG).toHaveLength(60);

    const keys = new Set(PROCEDURAL_FURNITURE_3D_CATALOG.map((item) => item.key));
    expect(keys.size).toBe(60);

    for (const item of PROCEDURAL_FURNITURE_3D_CATALOG) {
      expect(catalogData.categories, item.key).toHaveProperty([item.semanticCategory]);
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

  it("maps every catalog style to a model of its own category", () => {
    expect(Object.keys(STYLE_MODEL_KEYS).sort()).toEqual(furnitureStyles.map((style) => style.key).sort());
    for (const style of furnitureStyles) {
      const model = PROCEDURAL_FURNITURE_3D_CATALOG.find((entry) => entry.key === STYLE_MODEL_KEYS[style.key]);
      expect(model?.semanticCategory, style.key).toBe(style.categoryId);
      // 款式优先于名称和尺寸：名称写成默认款、尺寸改小也不变
      const node = makeNode({ categoryId: style.categoryId, presetId: stylePresetId(style.key), label: catalogData.categories[style.categoryId as keyof typeof catalogData.categories].label, width: .5, depth: .5 });
      expect(resolveProceduralModelKey(node), style.key).toBe(STYLE_MODEL_KEYS[style.key]);
    }
    // 款式不属于该品类时按品类处理
    expect(resolveProceduralModelKey(makeNode({ categoryId: "chair", presetId: stylePresetId("sofa-corner"), label: "", width: .45, depth: .5 }))).toBe("dining-chair");
  });

  it("draws the wall-mounted water heater within its own height", () => {
    const size = measure(makeNode({ categoryId: "water-heater", label: "电热水器", width: .8, depth: .45, height: .88, isWallMounted: true }));
    expect(size.y).toBeCloseTo(.88, 2);
    // 两端封头略出 10 mm，属参考模型造型
    expect(size.x).toBeLessThanOrEqual(.82);
  });

  it("keeps floor-standing water heaters from older plans below the ceiling", () => {
    const { min, max } = bounds(makeNode({ categoryId: "storage-cabinet", label: "电热水器", width: .8, depth: .45, height: 1.8 }));
    expect(min.y).toBeGreaterThanOrEqual(0);
    expect(max.y).toBeCloseTo(1.8, 1);
  });

  it("puts the bay cushion pillows at both ends of the long side", () => {
    const [width, depth, height] = catalogData.categories["bay-cushion"].sizes[0].map((mm) => mm * MM_TO_M);
    const group = createProceduralFurniture3D(makeNode({ categoryId: "bay-cushion", label: "", width, depth, height }));
    group.updateMatrixWorld(true);
    const pillows: THREE.Box3[] = [];
    group.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const box = new THREE.Box3().setFromObject(obj);
      if (box.max.y > .8) pillows.push(box);
    });
    pillows.sort((a, b) => a.min.x - b.min.x);
    expect(pillows).toHaveLength(2);
    expect(pillows[0].max.x).toBeLessThan(-.6);
    expect(pillows[1].min.x).toBeGreaterThan(.6);
    const size = new THREE.Box3().setFromObject(group).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(width, 1);
    expect(size.z).toBeCloseTo(depth, 1);
  });

  it("reaches 59 of the 60 models from a style or from a category with its size", () => {
    // 「椅子」与「餐椅」造型相同，合并到餐椅
    const merged = new Set(["chair"]);
    const styleOf = new Map(Object.entries(STYLE_MODEL_KEYS).map(([style, key]) => [key, style]));
    for (const entry of PROCEDURAL_FURNITURE_3D_CATALOG) {
      if (merged.has(entry.key)) continue;
      const style = styleOf.get(entry.key);
      const node = makeNode({
        categoryId: entry.semanticCategory,
        presetId: style ? stylePresetId(style) : `${entry.semanticCategory}-1`,
        label: "",
        width: entry.widthMm * MM_TO_M,
        depth: entry.depthMm * MM_TO_M,
        height: entry.heightMm * MM_TO_M,
        isWallMounted: isWallMounted({ categoryId: entry.semanticCategory }),
      });
      expect(resolveProceduralModelKey(node), entry.key).toBe(entry.key);
    }
  });

  it("builds a multi-mesh 3D group with finite bounds for every one of the 60 models", () => {
    for (const entry of PROCEDURAL_FURNITURE_3D_CATALOG) {
      const node = makeNode({
        id: `test-${entry.key}`,
        categoryId: entry.semanticCategory,
        presetId: "",
        label: entry.name,
        width: entry.widthMm * MM_TO_M,
        depth: entry.depthMm * MM_TO_M,
        height: entry.heightMm * MM_TO_M,
        isWallMounted: isWallMounted({ categoryId: entry.semanticCategory }),
      });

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
        isWallMounted: isWallMounted({ categoryId }),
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
        presetId: "style:sofa-corner",
        label: "转角沙发",
        width: w,
        depth: d,
        height: 0.85,
      }),
    );

    // 靠背在 +z 侧，贵妃榻在 +x 侧向 -z 延伸
    const seat = Math.min(0.95, d * 0.56, w * 0.4);
    group.updateMatrixWorld(true);
    const legs: THREE.Vector3[] = [];
    group.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh) || !(obj.geometry instanceof THREE.CylinderGeometry)) return;
      const box = new THREE.Box3().setFromObject(obj);
      if (box.max.y < 0.12) legs.push(box.getCenter(new THREE.Vector3()));
    });

    expect(legs).toHaveLength(6);
    for (const { x, z } of legs) {
      const inMainSeat = Math.abs(x) <= w / 2 && z >= d / 2 - seat && z <= d / 2;
      const inChaise = x >= w / 2 - seat && x <= w / 2 && Math.abs(z) <= d / 2;
      expect(inMainSeat || inChaise).toBe(true);
    }
    const chaiseFrontLegs = legs.filter(({ z }) => z < -d / 2 + 0.15);
    expect(chaiseFrontLegs).toHaveLength(2);
    for (const { x } of chaiseFrontLegs) expect(x).toBeGreaterThan(w / 2 - seat);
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

    const dresserHeights = [0.54, 0.55, 0.75, 0.8, 1.0, 1.2, 1.4, 1.6];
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

    // 台面高度与总高均单调递增
    for (let i = 1; i < dresserHeights.length; i += 1) {
      expect(tableTops[i]).toBeGreaterThan(tableTops[i - 1]);
      expect(totalTops[i]).toBeGreaterThan(totalTops[i - 1]);
    }

    // 明显更高时镜子计入总高 h，且台面随 h 升高
    expect(Math.abs(totalTops[6] - 1.4)).toBeLessThan(0.06);
    expect(totalTops[7]).toBeCloseTo(1.6, 2);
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
        .filter((child) => child instanceof THREE.Group && !child.userData.diningTable)
        .map((child) => new THREE.Box3().setFromObject(child));
      expect(chairs).toHaveLength(diningSeats({ width: width * 1000 }));
      chairs.forEach((a, i) => chairs.slice(i + 1).forEach((b) => {
        const overlapX = Math.min(a.max.x, b.max.x) - Math.max(a.min.x, b.min.x);
        const overlapZ = Math.min(a.max.z, b.max.z) - Math.max(a.min.z, b.min.z);
        expect(Math.min(overlapX, overlapZ)).toBeLessThanOrEqual(0.001);
      }));
    }
  });

  it("casts shadows only from meshes with an opaque part", () => {
    const geometry = new THREE.BoxGeometry(1, 1, 1);
    const opaque = new THREE.MeshStandardMaterial();
    const glass = new THREE.MeshStandardMaterial({ transparent: true, opacity: 0.3 });
    expect(shouldCastShadow(new THREE.Mesh(geometry, opaque))).toBe(true);
    expect(shouldCastShadow(new THREE.Mesh(geometry, glass))).toBe(false);
    expect(shouldCastShadow(new THREE.Mesh(geometry, [glass, glass]))).toBe(false);
    expect(shouldCastShadow(new THREE.Mesh(geometry, [glass, opaque]))).toBe(true);

    const shower = createProceduralFurniture3D(makeNode({ categoryId: "shower", label: "淋浴房", width: 0.9, depth: 0.9, height: 2.1 }));
    const casts = new Set<string>();
    shower.traverse((obj) => {
      if (obj instanceof THREE.Mesh && !Array.isArray(obj.material)) casts.add(`${Boolean(obj.material.transparent)}:${obj.castShadow}`);
    });
    expect([...casts].sort()).toEqual(["false:true", "true:false"]);
  });

  it("scales reference models to the real item height", () => {
    for (const [categoryId, width, depth, height] of [
      ["sofa", 2.4, 0.95, 0.85], ["wardrobe", 2.4, 0.6, 2.2], ["wardrobe", 1.2, 0.6, 1.9],
      ["storage-cabinet", 1.2, 0.45, 1.8], ["refrigerator", 0.6, 0.65, 1.75], ["wall-tv", 1.45, 0.06, 0.83],
    ] as const) {
      const size = measure(makeNode({ categoryId, label: "", width, depth, height }));
      expect(Math.abs(size.y - height), categoryId).toBeLessThan(0.04);
    }
  });

  it("puts the back of reference models on the +z side", () => {
    const bed = createProceduralFurniture3D(makeNode({ categoryId: "bed", label: "", width: 1.8, depth: 2, height: 1 }));
    bed.updateMatrixWorld(true);
    let headboardZ = 0;
    bed.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      const box = new THREE.Box3().setFromObject(obj);
      if (box.max.y > 0.99 && box.max.x - box.min.x > 1.7) headboardZ = box.getCenter(new THREE.Vector3()).z;
    });
    expect(headboardZ).toBeGreaterThan(0.9);
  });

  it("leaves out built-in wall parts unless the wall behind is free", () => {
    const counter = makeNode({ categoryId: "kitchen-cabinet", label: "", width: 1.2, depth: 0.6, height: 0.85 });
    // 背后的墙面：沿 x 方向，距家具中心 z，法线朝向家具
    const face = (z: number, top = 2.8, halfWidth = 3) => ({
      normal: { x: 0, y: 0, z: -1 },
      corners: [[-halfWidth, 0], [halfWidth, 0], [halfWidth, top], [-halfWidth, top]]
        .map(([x, y]) => ({ x, y, z })) as [Vec3, Vec3, Vec3, Vec3],
    });
    const scene = (data: Partial<Parameters<typeof needsWallClear>[1]> = {}) =>
      ({ wallFaces: [face(0.3)], openings: [], furniture: [], ...data });
    const opening = (x: number, z: number) => ({ center: { x, y: 1.5, z }, width: 1 });

    expect(needsWallClear(counter, scene())).toBe(false);
    expect(needsWallClear(counter, scene({ openings: [opening(0, 0.4)] }))).toBe(true);
    expect(needsWallClear(counter, scene({ openings: [opening(2, 0.4)] }))).toBe(false);
    // 离墙、矮墙、只有一半靠墙
    expect(needsWallClear(counter, scene({ wallFaces: [] }))).toBe(true);
    expect(needsWallClear(counter, scene({ wallFaces: [face(0.8)] }))).toBe(true);
    expect(needsWallClear(counter, scene({ wallFaces: [face(0.3, 1.1)] }))).toBe(true);
    expect(needsWallClear(counter, scene({ wallFaces: [face(0.3, 2.8, 0.3)] }))).toBe(true);
    // 朝向转 90° 后背面在 +x 侧
    const sideFace = {
      normal: { x: -1, y: 0, z: 0 },
      corners: [[-3, 0], [3, 0], [3, 2.8], [-3, 2.8]].map(([z, y]) => ({ x: 0.3, y, z })) as [Vec3, Vec3, Vec3, Vec3],
    };
    const turned = { ...counter, rotationY: Math.PI / 2 };
    expect(needsWallClear(turned, scene({ wallFaces: [sideFace] }))).toBe(false);
    expect(needsWallClear(turned, scene())).toBe(true);

    const tvCabinet = makeNode({ categoryId: "tv-cabinet", label: "", width: 1.8, depth: 0.4, height: 0.5 });
    const wallFaces = [face(0.2)];
    const wallTv = makeNode({ id: "tv", categoryId: "wall-tv", width: 1.45, position: { x: 0, y: 0.9, z: 0.17 } });
    expect(needsWallClear(tvCabinet, scene({ wallFaces, furniture: [wallTv] }))).toBe(true);
    // 挂在墙另一侧的不算
    for (const thickness of [0.1, 0.24]) {
      const nextRoom = { ...wallTv, rotationY: Math.PI, position: { x: 0, y: 0.9, z: 0.23 + thickness } };
      expect(needsWallClear(tvCabinet, scene({ wallFaces, furniture: [nextRoom] }))).toBe(false);
    }

    // 热水器、挂机空调只在高度重叠时让吊柜、镜子让位
    const vanity = makeNode({ categoryId: "vanity", label: "", width: 1, depth: 0.6, height: 0.8 });
    const appliance = (categoryId: string, y: number, height: number) =>
      scene({ furniture: [makeNode({ id: "wall", categoryId, width: 0.8, depth: 0.3, height, isWallMounted: true, position: { x: 0, y, z: 0.15 } })] });
    expect(needsWallClear(counter, appliance("water-heater", 1.3, 0.88))).toBe(true);
    expect(needsWallClear(vanity, appliance("water-heater", 1.3, 0.88))).toBe(true);
    expect(needsWallClear(counter, appliance("wall-air-conditioner", 2.1, 0.33))).toBe(true);
    expect(needsWallClear(vanity, appliance("wall-air-conditioner", 2.1, 0.33))).toBe(false);
    expect(needsWallClear(counter, appliance("wall-air-conditioner", 2.3, 0.33))).toBe(false);

    for (const node of [counter, tvCabinet, makeNode({ categoryId: "stove", label: "", width: 0.8, depth: 0.6, height: 0.85 })]) {
      expect(bounds(node, { keepWallClear: false }).max.y).toBeGreaterThan(1.6);
      expect(bounds(node, { keepWallClear: true }).max.y).toBeLessThan(1.3);
    }
  });

  it("does not stretch wall parts with the furniture height", () => {
    for (const [categoryId, height] of [
      ["kitchen-cabinet", 2.1], ["stove", 2.1], ["sink", 2.1], ["washbasin", 2], ["vanity", 4], ["tv-cabinet", 1], ["kitchen-cabinet", 1.1],
    ] as const) {
      const top = bounds(makeNode({ categoryId, label: "", width: 0.8, depth: 0.5, height })).max.y;
      expect(top, `${categoryId} ${height}`).toBeLessThanOrEqual(2.5);
    }
  });

  it("keeps the dresser stool and television inside the furniture width and depth", () => {
    for (const [width, depth, height] of [[1, 0.45, 0.75], [0.8, 0.4, 0.75], [0.8, 0.4, 0.55]]) {
      const { min } = bounds(makeNode({ categoryId: "dresser", label: "", width, depth, height }));
      expect(min.z).toBeGreaterThanOrEqual(-depth / 2 - 0.03);
    }
    expect(bounds(makeNode({ categoryId: "tv-cabinet", label: "", width: 1.2, depth: 0.4, height: 0.5 })).max.x).toBeLessThanOrEqual(0.601);
  });

  it("draws double basins and french doors from the resolved model, not the width", () => {
    const meshes = (categoryId: string, label: string, width: number) =>
      countMeshes(createProceduralFurniture3D(makeNode({ categoryId, label, width, depth: 0.6, height: 0.85 })));
    expect(meshes("vanity", "双盆浴室柜", 1)).toBe(meshes("vanity", "双盆浴室柜", 1.2));
    const pulls = (width: number) => {
      const fridge = createProceduralFurniture3D(makeNode({ categoryId: "refrigerator", label: "", width, depth: 0.7, height: 1.8 }));
      fridge.updateMatrixWorld(true);
      let doors = 0;
      fridge.traverse((obj) => {
        if (!(obj instanceof THREE.Mesh)) return;
        const size = new THREE.Box3().setFromObject(obj).getSize(new THREE.Vector3());
        if (size.y > 1.6 && size.x > 0.3 && size.x < width * 0.6) doors += 1;
      });
      return doors;
    };
    expect(pulls(0.83)).toBe(2);
    expect(pulls(0.7)).toBe(0);
  });

  it("draws three sofa seats from 2200mm like the 2D symbol", () => {
    const seats = (width: number) => countMeshes(createProceduralFurniture3D(makeNode({ categoryId: "sofa", label: "", width, depth: 0.9, height: 0.85 })));
    expect(seats(2.2)).toBe(seats(2.4));
    expect(seats(2.19)).toBeLessThan(seats(2.2));
  });

  it("keeps a water heater within its own height when only the body size is given", () => {
    for (const height of [0.45, 0.88]) {
      const { min, max } = bounds(makeNode({ categoryId: "storage-cabinet", label: "电热水器", width: 0.8, depth: 0.45, height }));
      expect(min.y).toBeCloseTo(0, 2);
      expect(max.y).toBeCloseTo(height, 2);
    }
  });

  it("merges parts by material without changing bounds, shadows or identity", () => {
    const node = makeNode({ categoryId: "shower", label: "", width: 0.9, depth: 0.9, height: 2.1 });
    const size = measure(node);
    const source = createProceduralFurniture3D(node);
    const sourceCount = countMeshes(source);
    const merged = mergeFurnitureMeshes(source);
    expect(countMeshes(merged)).toBeLessThan(sourceCount);
    const mergedSize = new THREE.Box3().setFromObject(merged).getSize(new THREE.Vector3());
    for (const axis of ["x", "y", "z"] as const) expect(mergedSize[axis]).toBeCloseTo(size[axis], 2);
    merged.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      expect(obj.userData.furnitureId).toBe(node.id);
      expect(obj.castShadow).toBe(shouldCastShadow(obj));
    });
  });

  it("renders open shower without glass walls while keeping enclosed shower partitioned", () => {
    const enclosed = createProceduralFurniture3D(
      makeNode({ categoryId: "shower", presetId: "shower-1", label: "淋浴间", width: 0.9, depth: 0.9, height: 2.1 }),
    );
    const open = createProceduralFurniture3D(
      makeNode({ categoryId: "shower", presetId: "shower-open-1", label: "开放淋浴", width: 0.7, depth: 0.7, height: 2.1 }),
    );
    const hasGlass = (group: THREE.Group) => {
      let found = false;
      group.traverse((obj) => {
        if (!(obj instanceof THREE.Mesh)) return;
        const mat = obj.material;
        if (mat instanceof THREE.Material && mat.transparent && mat.opacity < 0.9) found = true;
      });
      return found;
    };

    expect(enclosed.userData.proceduralModelKey).toBe("shower");
    expect(open.userData.proceduralModelKey).toBe("open_shower");
    expect(hasGlass(enclosed)).toBe(true);
    expect(hasGlass(open)).toBe(false);
    expect(countMeshes(open)).toBeGreaterThanOrEqual(4);
    expect(countMeshes(open)).toBeLessThan(countMeshes(enclosed));
    open.updateMatrixWorld(true);
    expect(new THREE.Box3().setFromObject(open).max.y).toBeGreaterThan(1.8);
  });

  it("keeps full multi-mesh geometry when item is outside bounds instead of reverting to a red box", () => {
    const inside = createProceduralFurniture3D(makeNode({ isOutside: false }));
    const outside = createProceduralFurniture3D(makeNode({ isOutside: true }));
    expect(countMeshes(outside)).toBe(countMeshes(inside));
    expect(countMeshes(outside)).toBeGreaterThanOrEqual(5);
  });
});
