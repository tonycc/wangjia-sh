import * as THREE from "three";
import { describe, expect, it } from "vitest";
import type { Document } from "@tonycc/plan-editor";
import {
  WINDOW_CURTAIN_ID_PREFIX,
  alongWall,
  buildPlanScene3DData,
  catalogModelUrl,
  expandPolygon,
  fitDistance,
  fitOnWall,
  frontOf,
  glbForwardAlignmentY,
  isDraggable,
  pickWallFace,
  planPointTo3D,
  planRotationTo3D,
  rayAtHeight,
  rayOnVerticalPlane,
  resolvePickTarget,
  resolveRoomMaterial,
  scenePointToPlan,
  wallRun,
  wallRunBehind,
  type FurnitureNode3D,
  type PlanScene3DData,
  type PlanePolygon,
} from "./planScene3d";

function sampleDocument(): Document {
  return {
    schemaVersion: 1,
    catalogVersion: "1",
    generatorVersion: "1",
    name: "测试户型",
    source: { kujialePlanId: "p-1", structureSnapshotId: "s-1" },
    nodes: {
      n1: { x: 0, y: 0 },
      n2: { x: 4000, y: 0 },
      n3: { x: 4000, y: 3000 },
      n4: { x: 0, y: 3000 },
    },
    walls: {
      w1: { a: "n1", b: "n2", thickness: 200, bottom: 0, top: 2800, structure: "load_bearing" },
      w2: { a: "n2", b: "n3", thickness: 120, bottom: 0, top: 2800, structure: "partition" },
      w3: { a: "n3", b: "n4", thickness: 200, bottom: 0, top: 2800, structure: "load_bearing" },
      w4: { a: "n4", b: "n1", thickness: 200, bottom: 0, top: 2800, structure: "load_bearing" },
      wv: { a: "n1", b: "n3", thickness: 100, bottom: 0, top: 2800, structure: "virtual" },
    },
    openings: {
      win1: {
        wallId: "w1",
        offset: 1000,
        width: 1500,
        sill: 900,
        head: 2200,
        kind: "window",
        hinge: null,
        swingSide: null,
      },
      door1: {
        wallId: "w2",
        offset: 800,
        width: 900,
        sill: 0,
        head: 2100,
        kind: "swing_door",
        hinge: "start",
        swingSide: "left",
      },
    },
    structuralElements: {},
    rooms: {
      r1: {
        name: "客厅",
        type: "living",
        floorMaterialId: "default",
        floorElevation: 0,
        ceilingHeight: 2800,
        anchor: { x: 2000, y: 1500 },
      },
    },
    furniture: {
      f1: {
        categoryId: "sofa",
        presetId: "custom:PF-SOFA-1",
        x: 2000,
        y: 1200,
        rotation: 90,
        width: 2400,
        depth: 950,
        height: 820,
        locked: false,
        origin: "user",
      },
    },
    measurements: {},
  };
}

function inRing([x, y]: [number, number], ring: [number, number][]): boolean {
  return ring.reduce((inside, [ax, ay], i) => {
    const [bx, by] = ring[(i + 1) % ring.length];
    return ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax ? !inside : inside;
  }, false);
}

/** 指定位置（m）是否有墙体或柱子。 */
function isSolid(scene: PlanScene3DData, x: number, y: number, z: number): boolean {
  const within = ({ outer, holes }: PlanePolygon) =>
    inRing([x, y], outer) && !holes.some((hole) => inRing([x, y], hole));
  return scene.solids.some((s) => z > s.bottom && z < s.top && s.polygons.some(within));
}

describe("planScene3d", () => {
  it("maps 2D world coordinates and rotations accurately to Three.js space", () => {
    const pos = planPointTo3D(2500, 1500, 800);
    expect(pos).toEqual({ x: 2.5, y: 0.8, z: -1.5 });
    expect(planRotationTo3D(90)).toBeCloseTo(Math.PI / 2, 6);
    expect(planRotationTo3D(180)).toBeCloseTo(Math.PI, 6);
    expect(glbForwardAlignmentY("+Z")).toBeCloseTo(Math.PI, 6);
    expect(glbForwardAlignmentY("-Z")).toBe(0);
  });

  it("cuts windows and doors out of walls and fills corners", () => {
    const scene = buildPlanScene3DData(sampleDocument());
    // w1 上的窗：中心 1m、宽 1.5m、高 0.9～2.2m
    expect(isSolid(scene, 1, 0, 0.5)).toBe(true);
    expect(isSolid(scene, 1, 0, 1.5)).toBe(false);
    expect(isSolid(scene, 1, 0, 2.5)).toBe(true);
    // w2 上的门：中心 0.8m、宽 0.9m、高 2.1m
    expect(isSolid(scene, 4, 0.8, 1)).toBe(false);
    expect(isSolid(scene, 4, 0.8, 2.5)).toBe(true);
    // 窗两侧合为整块，只在窗的上下各分一块，墙面中间没有接缝
    const pieces = scene.solids.filter((s) => s.id.startsWith("w1:"));
    expect(pieces.map((s) => [s.bottom, s.top].map((z) => Number(z.toFixed(3)))).sort()).toEqual([
      [0, 0.9], [0, 2.8], [2.2, 2.8],
    ]);
    // 外转角
    expect(isSolid(scene, -0.09, -0.09, 1)).toBe(true);
    expect(isSolid(scene, 4.05, -0.09, 1)).toBe(true);
  });

  it("measures door and window heights from the wall bottom", () => {
    const document = sampleDocument();
    document.walls.w2.bottom = -120;
    Object.assign(document.openings.door1, { sill: 120, head: 2220 });
    const scene = buildPlanScene3DData(document);
    const door = scene.openings.find((op) => op.id === "door1")!;
    expect(door.center.y - door.height / 2).toBeCloseTo(0);
    expect(door.center.y + door.height / 2).toBeCloseTo(2.1);
    expect(isSolid(scene, 4, 0.8, 2.05)).toBe(false);
    expect(isSolid(scene, 4, 0.8, 2.15)).toBe(true);
    // 门洞下方与地面齐平的墙体不绘制
    expect(scene.solids.every((s) => s.top > 0.01)).toBe(true);
  });

  it("draws pillars but not beams", () => {
    const document = sampleDocument();
    const square = (x: number, y: number) => [
      { x, y }, { x: x + 400, y }, { x: x + 400, y: y + 400 }, { x, y: y + 400 },
    ];
    document.structuralElements = {
      pillar1: { kind: "pillar", polygon: square(2000, 2000), bottom: 0, top: null },
      beam1: { kind: "beam", polygon: square(1000, 2000), bottom: 2400, top: 2800 },
    };
    const scene = buildPlanScene3DData(document);
    const pillar = scene.solids.find((s) => s.id === "pillar1")!;
    expect(pillar.structure).toBe("load_bearing");
    expect(pillar.top).toBeCloseTo(2.8);
    expect(isSolid(scene, 2.2, 2.2, 1)).toBe(true);
    expect(isSolid(scene, 1.2, 2.2, 2.6)).toBe(false);
  });

  it("expands polygons outward and shrinks holes regardless of winding", () => {
    const ring: [number, number][] = [[0, 0], [4, 0], [4, 4], [0, 4]];
    const hole: [number, number][] = [[1, 1], [2, 1], [2, 2], [1, 2]];
    for (const outer of [ring, [...ring].reverse()]) {
      const expanded = expandPolygon({ outer, holes: [hole, [...hole].reverse()] }, 0.1);
      const range = (points: [number, number][]) => [Math.min(...points.flat()), Math.max(...points.flat())];
      expect(range(expanded.outer)[0]).toBeCloseTo(-0.1);
      expect(range(expanded.outer)[1]).toBeCloseTo(4.1);
      for (const shrunk of expanded.holes) {
        expect(range(shrunk)[0]).toBeCloseTo(1.1);
        expect(range(shrunk)[1]).toBeCloseTo(1.9);
      }
    }
  });

  it("builds rooms, filters virtual walls, and resolves linked GLB urls for furniture", () => {
    const doc = sampleDocument();
    const customMap = new Map([
      [
        "custom:PF-SOFA-1",
        {
          id: "item-1",
          code: "PF-SOFA-1",
          preset_id: "custom:PF-SOFA-1",
          name: "意式三人沙发",
          semantic_category: "sofa",
          space_group: "客厅",
          source_kind: "custom" as const,
          width_mm: 2400,
          depth_mm: 950,
          height_mm: 820,
          resize_mode: "proportional" as const,
          design_asset_id: "asset-1",
          linked_asset_code: "DA-SOFA01",
          linked_asset_name: "意式三人沙发",
          model_glb_url: "https://storage.test/sofa-lod2.glb",
          image_url: null,
        },
      ],
    ]);

    const data = buildPlanScene3DData(doc, {
      customByPresetId: customMap,
      outsideFurnitureIds: new Set(["f1"]),
    });

    // 虚墙 wv（对角线）不应生成实体
    expect(data.solids.some((solid) => solid.id.startsWith("wv"))).toBe(false);
    expect(isSolid(data, 2, 1.5, 1)).toBe(false);
    expect(data.openings).toHaveLength(2);
    // opening.offset 为洞口中心点（win1: offset=1000, width=1500 -> center.x = 1.0m）
    const win1 = data.openings.find((op) => op.id === "win1")!;
    expect(win1.center.x).toBeCloseTo(1.0, 5);
    expect(win1.width).toBeCloseTo(1.5, 5);
    // 客厅在 y=[0, 3000]（3D 中为 z=[-3, 0]），w1 在 z=0，故室内侧为 -Z（curtainSide === -1）
    expect(win1.curtainSide).toBe(-1);
    expect(win1.curtainStyle).toBe("drape");
    // 家具列表含文档内沙发 f1 + 窗户自动派生的可换款默认窗帘节点
    expect(data.furniture).toHaveLength(2);
    const autoCurtain = data.furniture.find((item) => item.id === `${WINDOW_CURTAIN_ID_PREFIX}win1`)!;
    expect(autoCurtain).toBeTruthy();
    expect(autoCurtain.categoryId).toBe("curtain");
    expect(autoCurtain.isVirtualWindowCurtain).toBe(true);

    const sofa = data.furniture.find((item) => item.id === "f1")!;
    expect(sofa.label).toBe("意式三人沙发");
    expect(sofa.position).toEqual({ x: 2, y: 0, z: -1.2 });
    expect(sofa.rotationY).toBeCloseTo(Math.PI / 2, 6);
    expect(sofa.width).toBeCloseTo(2.4, 5);
    expect(sofa.depth).toBeCloseTo(0.95, 5);
    expect(sofa.height).toBeCloseTo(0.82, 5);
    expect(sofa.modelGlbUrl).toBe("https://storage.test/sofa-lod2.glb");
    // 关联的资产不在 3D 家具库里，仍以资产 ID 作键，并能查到最新地址
    expect(sofa.modelKey).toBe("asset-1");
    expect(catalogModelUrl({ items: [...customMap.values()], url_expires_in_seconds: 900 }, "asset-1")).toBe(sofa.modelGlbUrl);
    expect(autoCurtain.modelKey).toBeUndefined();
    expect(sofa.isOutside).toBe(true);
  });

  it("defaults to closest 3D library asset by category and honors explicit asset:<id> preset", () => {
    const doc = sampleDocument();
    doc.furniture.f1.presetId = "sofa-1"; // 未显式绑定 3D 资产的内置沙发 (2400x950x820)
    const assets3d = [
      {
        id: "asset-sofa-small",
        code: "DA-SOFA-S",
        name: "双人布艺沙发",
        semantic_category: "sofa",
        layout_category: "sofa",
        space_group: "客厅",
        width_mm: 1600,
        depth_mm: 850,
        height_mm: 800,
        model_glb_url: "https://storage.test/sofa-small.glb",
        thumbnail_url: null,
      },
      {
        id: "asset-sofa-match",
        code: "DA-SOFA-M",
        name: "三人意式沙发",
        semantic_category: "sofa",
        layout_category: "sofa",
        space_group: "客厅",
        width_mm: 2450,
        depth_mm: 960,
        height_mm: 830,
        model_glb_url: "https://storage.test/sofa-match.glb",
        thumbnail_url: null,
      },
    ];

    // 默认按尺寸最接近匹配到 asset-sofa-match
    const defaultData = buildPlanScene3DData(doc, { assets3d });
    expect(defaultData.furniture[0].resolvedAsset3DId).toBe("asset-sofa-match");
    expect(defaultData.furniture[0].modelGlbUrl).toBe("https://storage.test/sofa-match.glb");
    expect(defaultData.furniture[0].modelKey).toBe("asset-sofa-match");
    expect(catalogModelUrl({ assets_3d: assets3d, url_expires_in_seconds: 900 }, "asset-sofa-match")).toBe("https://storage.test/sofa-match.glb");

    // 更换为 asset:asset-sofa-small 后精确使用对应 3D 资产
    doc.furniture.f1.presetId = "asset:asset-sofa-small";
    const explicitData = buildPlanScene3DData(doc, { assets3d });
    expect(explicitData.furniture[0].resolvedAsset3DId).toBe("asset-sofa-small");
    expect(explicitData.furniture[0].modelGlbUrl).toBe("https://storage.test/sofa-small.glb");
    expect(explicitData.furniture[0].label).toBe("双人布艺沙发");
  });

  it("maps room types to exact reference floor materials and palette", () => {
    expect(resolveRoomMaterial("bedroom", "default")).toEqual({ material: "wood", color: 0xccb08c });
    expect(resolveRoomMaterial("study", "default")).toEqual({ material: "wood", color: 0xccb08c });
    expect(resolveRoomMaterial("living", "default")).toEqual({ material: "default", color: 0xe2d7c5 });
    expect(resolveRoomMaterial("dining", "default")).toEqual({ material: "default", color: 0xe2d7c5 });
    expect(resolveRoomMaterial("bathroom", "default")).toEqual({ material: "wet_tile", color: 0xbeb9b0 });
    expect(resolveRoomMaterial("kitchen", "default")).toEqual({ material: "kitchen_tile", color: 0xdad0be });
    expect(resolveRoomMaterial("balcony", "default")).toEqual({ material: "kitchen_tile", color: 0xdad0be });
  });

  it("matches 3D library curtain GLB by default and skips virtual curtain when persisted curtain exists", () => {
    const doc = sampleDocument();
    const assets3d = [
      {
        id: "asset-curtain-1",
        code: "DA-CURTAIN-1",
        name: "奶油亚麻双层窗帘",
        semantic_category: "curtain",
        layout_category: "curtain",
        space_group: "客厅",
        width_mm: 1800,
        depth_mm: 160,
        height_mm: 2400,
        model_glb_url: "https://storage.test/curtain-linen.glb",
        thumbnail_url: null,
      },
    ];

    const data = buildPlanScene3DData(doc, { assets3d });
    const virtualCurtain = data.furniture.find(
      (item) => item.id === `${WINDOW_CURTAIN_ID_PREFIX}win1`,
    )!;
    expect(virtualCurtain.resolvedAsset3DId).toBe("asset-curtain-1");
    expect(virtualCurtain.modelGlbUrl).toBe("https://storage.test/curtain-linen.glb");
    expect(virtualCurtain.label).toBe("奶油亚麻双层窗帘");

    // 当窗户室内侧已落位真实 curtain 家具后，不再重复生成虚拟窗帘
    doc.furniture.c1 = {
      categoryId: "curtain",
      presetId: "asset:asset-curtain-1",
      x: virtualCurtain.planXMm!,
      y: virtualCurtain.planYMm!,
      rotation: virtualCurtain.planRotationDeg!,
      width: 1700,
      depth: 160,
      height: 2240,
      locked: false,
      origin: "user",
    };
    const persistedData = buildPlanScene3DData(doc, { assets3d });
    expect(
      persistedData.furniture.some((item) => item.id === `${WINDOW_CURTAIN_ID_PREFIX}win1`),
    ).toBe(false);
    const persistedCurtain = persistedData.furniture.find((item) => item.id === "c1")!;
    expect(persistedCurtain.modelGlbUrl).toBe("https://storage.test/curtain-linen.glb");
  });

  it("hangs wall decor at its elevation with its real thickness and includes it in the scene height", () => {
    const document = sampleDocument();
    document.furniture = {
      art: {
        categoryId: "wall-art",
        presetId: "wall-art-1",
        x: 2000,
        y: 120,
        rotation: 0,
        width: 900,
        depth: 40,
        height: 600,
        elevation: 2600,
        locked: false,
        origin: "user",
      },
    };
    const scene = buildPlanScene3DData(document);
    const art = scene.furniture.find((item) => item.id === "art")!;
    expect(art).toMatchObject({ isWallMounted: true, depth: 0.04, height: 0.6 });
    expect(art.position.y).toBeCloseTo(2.6);
    expect(scene.bounds.maxY).toBeCloseTo(3.2);
  });

  it("places wall faces 3mm inside the room with world-aligned texture coordinates", () => {
    const document = sampleDocument();
    delete document.walls.wv;
    document.rooms.r1.wallMaterialId = "wall-tile-1";
    const { wallFaces } = buildPlanScene3DData(document);
    expect(wallFaces.length).toBeGreaterThan(0);
    expect(new Set(wallFaces.map((face) => face.materialId))).toEqual(new Set(["wall-tile-1"]));

    // w3 厚 200mm，位于 y=3000，内侧墙面在 y=2900。
    const north = wallFaces.filter((face) => face.normal.z > 0.99);
    expect(north.length).toBeGreaterThan(0);
    for (const { corners, uvs } of north) {
      const [left, right, rightTop] = corners;
      corners.forEach((corner) => expect(corner.z).toBeCloseTo(-2.897, 6));
      // 从房间内看左下、右下、右上，水平和竖直都按真实尺寸铺设。
      expect(right.x).toBeGreaterThan(left.x);
      expect(Math.abs(uvs[1][0] - uvs[0][0])).toBeCloseTo(right.x - left.x, 6);
      expect(uvs[2][1] - uvs[1][1]).toBeCloseTo(rightTop.y - right.y, 6);
    }
  });

  it("picks the nearest wall face seen from inside the room", () => {
    const document = sampleDocument();
    delete document.walls.wv;
    const { wallFaces } = buildPlanScene3DData(document);
    const north = { x: 0, y: 0, z: -1 };
    expect(wallFaces.every((face) => face.materialId === null)).toBe(true);

    const hit = pickWallFace(wallFaces, { x: 3, y: 1.5, z: -1.5 }, north);
    expect(hit?.face.roomId).toBe("r1");
    expect(hit?.distance).toBeCloseTo(1.397, 6);
    // 从外侧看穿过南墙，命中的仍是北墙朝向房间的一面。
    expect(pickWallFace(wallFaces, { x: 3, y: 1.5, z: 5 }, north)?.distance).toBeCloseTo(7.897, 6);
    // 忽略近裁剪面以内的墙面。
    expect(pickWallFace(wallFaces, { x: 3, y: 1.5, z: -2.7 }, north)?.distance).toBeCloseTo(0.197, 6);
    expect(pickWallFace(wallFaces, { x: 3, y: 1.5, z: -2.7 }, north, 0.3)).toBeNull();
    // 高过墙顶、背对墙面时不命中。
    expect(pickWallFace(wallFaces, { x: 3, y: 3, z: -1.5 }, north)).toBeNull();
    expect(pickWallFace(wallFaces, { x: 3, y: 1.5, z: -5 }, north)).toBeNull();
    // 窗洞处没有墙面，窗台以下有。
    const south = { x: 0, y: 0, z: 1 };
    expect(pickWallFace(wallFaces, { x: 1, y: 1.5, z: -1.5 }, south)).toBeNull();
    expect(pickWallFace(wallFaces, { x: 1, y: 0.5, z: -1.5 }, south)?.face.roomId).toBe("r1");
  });

  it("applies single-wall grille material override on top of room material while keeping wall decor", () => {
    const document = sampleDocument();
    delete document.walls.wv;
    document.rooms.r1.wallMaterialId = "wall-paint-beige";
    const initial = buildPlanScene3DData(document);
    const northFace = initial.wallFaces.find((face) => face.normal.z > 0.99)!;
    expect(northFace.wallId).toBe("w3");
    expect(northFace.faceKey).toBeTruthy();

    document.rooms.r1.wallFaceMaterials = { [northFace.faceKey!]: "wall-grille-1" };
    document.furniture.tv = {
      categoryId: "wall-tv",
      presetId: "wall-tv-1",
      x: 2000,
      y: 2870,
      rotation: 90,
      width: 1450,
      depth: 60,
      height: 830,
      elevation: 900,
      locked: false,
      origin: "user",
    };

    const scene = buildPlanScene3DData(document);
    const northFaces = scene.wallFaces.filter((face) => face.wallId === "w3");
    const otherFaces = scene.wallFaces.filter((face) => face.wallId !== "w3");
    expect(northFaces.every((face) => face.materialId === "wall-grille-1")).toBe(true);
    expect(otherFaces.every((face) => face.materialId === "wall-paint-beige")).toBe(true);
    expect(scene.furniture.some((item) => item.id === "tv" && item.isWallMounted)).toBe(true);
  });
});

describe("resolvePickTarget", () => {
  const solid = (distance: number) => ({ distance, seeThrough: false });
  const glass = (distance: number) => ({ distance, seeThrough: true });

  it("点墙顶时不选中墙后的家具", () => {
    expect(resolvePickTarget(8, null, [solid(5)])).toBeNull();
    expect(resolvePickTarget(8, 9, [solid(5)])).toBeNull();
  });

  it("家具和墙面按先后选中较近的一个", () => {
    expect(resolvePickTarget(4, 5, [solid(5)])).toBe("furniture");
    expect(resolvePickTarget(6, 5, [solid(5)])).toBe("wall");
    expect(resolvePickTarget(null, 5, [solid(5)])).toBe("wall");
    expect(resolvePickTarget(4, null, [solid(6)])).toBe("furniture");
    expect(resolvePickTarget(null, null, [solid(6)])).toBeNull();
  });

  it("隔着玻璃能选中家具，不能选中墙面", () => {
    expect(resolvePickTarget(4, 5, [glass(3), solid(5)])).toBe("furniture");
    expect(resolvePickTarget(null, 5, [glass(3), solid(5)])).toBeNull();
    expect(resolvePickTarget(6, 5, [glass(3), solid(5)])).toBeNull();
  });
});

describe("dragging furniture", () => {
  it("converts a scene point back to plan millimetres", () => {
    const { x, z } = planPointTo3D(1234, 5678);
    expect(scenePointToPlan(x, z)).toEqual({ x: 1234, y: 5678 });
  });

  it("finds where a ray crosses a horizontal plane in front of it", () => {
    const origin = { x: 1, y: 5, z: 2 };
    expect(rayAtHeight(origin, { x: 0.6, y: -0.8, z: 0 }, 1)).toEqual({ x: 4, z: 2 });
    expect(rayAtHeight(origin, { x: 1, y: 0, z: 0 }, 1)).toBeNull();
    expect(rayAtHeight(origin, { x: 0.6, y: 0.8, z: 0 }, 1)).toBeNull();
  });

  it("finds where a ray crosses a wall plane in front of it", () => {
    const plane = { point: { x: 0, z: -3 }, normal: { x: 0, z: 1 } };
    expect(rayOnVerticalPlane({ x: 1, y: 2, z: 1 }, { x: 0, y: -0.6, z: -0.8 }, plane)).toEqual({ x: 1, y: -1, z: -3 });
    expect(rayOnVerticalPlane({ x: 1, y: 2, z: 1 }, { x: 1, y: 0, z: 0 }, plane)).toBeNull();
    expect(rayOnVerticalPlane({ x: 1, y: 2, z: 1 }, { x: 0, y: 0, z: 1 }, plane)).toBeNull();
  });

  it("derives the front and local +X direction from the rotation", () => {
    for (const degrees of [0, 90, 180, 270, 30]) {
      const rotationY = planRotationTo3D(degrees);
      const front = frontOf(rotationY);
      // Three.js 绕 Y 轴旋转：(1, 0, 0) -> (cos, 0, -sin)
      const along = alongWall(front);
      expect(along.x).toBeCloseTo(Math.cos(rotationY), 6);
      expect(along.z).toBeCloseTo(-Math.sin(rotationY), 6);
    }
  });

  const runAt = (document: Document, origin: { x: number; z: number }, direction: { x: number; z: number }, y = 0.3) => {
    const { wallFaces } = buildPlanScene3DData(document);
    const hit = pickWallFace(wallFaces, { ...origin, y }, { ...direction, y: 0 });
    return wallRun(wallFaces, hit!.face);
  };
  const size = { width: 0.9, height: 0.6 };

  it("treats wall pieces around a window as one wall and stops at its ends", () => {
    const document = sampleDocument();
    delete document.walls.wv;
    const run = runAt(document, { x: 1, z: -1.5 }, { x: 0, z: 1 });
    expect(run.end - run.start).toBeCloseTo(3.84, 6);
    // 指着窗台以下时，高度仍以整面墙的墙顶为限，窗户冲突由校验提示。
    expect(fitOnWall(run, { x: 1, z: -0.12 }, 5, size)).toMatchObject({ x: 1, y: expect.closeTo(2.2, 6) });
    expect(fitOnWall(run, { x: 9, z: -0.12 }, 1.234, size)).toMatchObject({ x: expect.closeTo(3.49, 2), y: 1.234 });
    expect(fitOnWall(run, { x: -9, z: -0.12 }, -1, size)).toMatchObject({ x: expect.closeTo(0.55, 2), y: 0 });
    expect(fitOnWall(run, { x: 9, z: -0.12 }, 1, { width: 6, height: 0.6 }).x).toBeCloseTo(2.02, 2);
  });

  it("does not continue onto a collinear wall of the next room", () => {
    const document = sampleDocument();
    const { wallFaces } = buildPlanScene3DData(document);
    const [face] = wallFaces;
    const next = { ...face, roomId: "next" };
    expect(wallRun([face, next], face).faces).toEqual([face]);
  });

  it("limits the height by the ceiling and by the lowest wall behind the item", () => {
    const low = sampleDocument();
    delete low.walls.wv;
    low.rooms.r1.ceilingHeight = 2600;
    const run = runAt(low, { x: 1, z: -1.5 }, { x: 0, z: 1 });
    expect(fitOnWall(run, { x: 3, z: -0.12 }, 2.5, size).y).toBeCloseTo(2, 6);

    const [face] = run.faces.filter((f) => f.corners[2].y > 2.5);
    const [left, right, rightTop, leftTop] = face.corners;
    const short = { ...face, corners: [left, right, { ...rightTop, y: 1.2 }, { ...leftTop, y: 1.2 }] as typeof face.corners };
    const center = { x: (left.x + right.x) / 2, z: left.z };
    expect(fitOnWall(wallRun([short], short), center, 1.1, size).y).toBeCloseTo(0.6, 6);
  });

  it("places wall decor above a raised floor and finds its wall", () => {
    const document = sampleDocument();
    delete document.walls.wv;
    document.rooms.r1.floorElevation = 300;
    document.furniture.art = {
      ...document.furniture.f1, categoryId: "wall-art", presetId: "wall-art-1",
      x: 3000, y: 120, rotation: 0, width: 900, depth: 40, height: 600, elevation: 1200,
    };
    const { furniture, wallFaces } = buildPlanScene3DData(document);
    const art = furniture.find(({ id }) => id === "art")!;
    expect(art.position.y).toBeCloseTo(1.5, 6);
    expect(furniture.find(({ id }) => id === "f1")!.position.y).toBe(0);
    expect(wallRunBehind(wallFaces, art)).toMatchObject({ floor: 0.3, normal: { z: -1 } });
    expect(wallRunBehind(wallFaces, { ...art, position: { ...art.position, z: -1 } })).toBeNull();
  });

  it("excludes curtains generated from windows", () => {
    const item = { id: "a" } as FurnitureNode3D;
    expect(isDraggable(item)).toBe(true);
    expect(isDraggable({ ...item, isWallMounted: true })).toBe(true);
    expect(isDraggable({ ...item, isVirtualWindowCurtain: true })).toBe(false);
  });

  it("builds a solid bay_sill platform between a low curb wall and a parallel exterior window, absorbing the curb wall", () => {
    const document = sampleDocument();
    // sampleDocument() 的西外墙 w4 在 x=0（厚 200），在其内侧 x=700 处加一道高 330 mm 的飘窗反坎矮墙，
    // 并在 w4 上加一扇 sill=450 mm 的外窗。
    document.nodes.bayA = { x: 700, y: 800 };
    document.nodes.bayB = { x: 700, y: 2600 };
    document.walls.bayCurb = { a: "bayA", b: "bayB", thickness: 120, bottom: 0, top: 330, structure: "load_bearing" };
    // 另加一道不临窗的独立矮墙，不应被误判为飘窗台。
    document.nodes.lowA = { x: 2000, y: 1200 };
    document.nodes.lowB = { x: 3000, y: 1200 };
    document.walls.freeLow = { a: "lowA", b: "lowB", thickness: 120, bottom: 0, top: 900, structure: "partition" };
    document.openings.bayWin = {
      wallId: "w4", offset: 1700, width: 1600, sill: 450, head: 2150, kind: "window", hinge: null, swingSide: null,
    };

    const scene = buildPlanScene3DData(document);
    const sill = scene.solids.find((s) => s.id === "bay-sill:bayCurb");
    expect(sill).toBeDefined();
    expect(sill!.structure).toBe("bay_sill");
    expect(sill!.bottom).toBeCloseTo(0);
    expect(sill!.top).toBeCloseTo(0.45);
    // 飘窗台应填满从外窗墙内表面 (x=0.1m) 到矮墙内表面 (x=0.76m) 的实心台体，且原矮墙不再单独重复生成。
    expect(isSolid(scene, 0.4, 1.7, 0.25)).toBe(true);
    expect(isSolid(scene, 0.4, 1.7, 0.8)).toBe(false);
    expect(scene.solids.some((s) => s.id.startsWith("bayCurb:"))).toBe(false);
    // 独立矮墙未被误转为 bay_sill。
    expect(scene.solids.some((s) => s.id === "bay-sill:freeLow")).toBe(false);
    expect(scene.solids.some((s) => s.id.startsWith("freeLow:"))).toBe(true);
  });

  it("keeps open shower (shower-open-1) on open_shower procedural model instead of matching an enclosed shower GLB", () => {
    const document = sampleDocument();
    document.furniture.openShower = {
      ...document.furniture.f1,
      categoryId: "shower",
      presetId: "shower-open-1",
      x: 1000,
      y: 1000,
      width: 900,
      depth: 900,
      height: 2100,
    };
    const scene = buildPlanScene3DData(document, {
      assets3d: [
        {
          id: "asset-shower-cabin",
          code: "shower-cabin-1",
          name: "玻璃淋浴房",
          semantic_category: "shower",
          layout_category: "shower",
          replace_category: "shower",
          space_group: "卫浴",
          width_mm: 900,
          depth_mm: 900,
          height_mm: 2100,
          model_glb_url: "https://storage.test/shower-cabin.glb",
          thumbnail_url: null,
        },
      ],
    });
    const node = scene.furniture.find((f) => f.id === "openShower")!;
    expect(node).toBeDefined();
    expect(node.modelGlbUrl).toBeUndefined();
    expect(node.resolvedAsset3DId).toBeUndefined();
  });
});

describe("fitDistance", () => {
  const bounds = { minX: -6, maxX: 6, minZ: -3, maxZ: 5, maxY: 2.8 };
  const target = { x: 0, y: 0.25, z: 1 };

  it.each([[0.5], [0.93], [1.3], [1.8]])("keeps every corner inside a view with aspect %s, without going needlessly far", (aspect) => {
    const direction = new THREE.Vector3(0.24, 0.9, 0.56).normalize();
    const distance = fitDistance(bounds, target, direction, 32, aspect);
    const camera = new THREE.PerspectiveCamera(32, aspect, 0.1, 200);
    camera.position.set(target.x, target.y, target.z).addScaledVector(direction, distance);
    camera.lookAt(target.x, target.y, target.z);
    camera.updateMatrixWorld();
    const reach = [bounds.minX, bounds.maxX].flatMap((x) => [0, bounds.maxY].flatMap((y) => [bounds.minZ, bounds.maxZ].map((z) => {
      const p = new THREE.Vector3(x, y, z).project(camera);
      return Math.max(Math.abs(p.x), Math.abs(p.y));
    })));
    expect(Math.max(...reach)).toBeCloseTo(0.92, 5);
  });
});
