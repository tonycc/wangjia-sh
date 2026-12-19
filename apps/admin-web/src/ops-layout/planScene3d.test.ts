import { describe, expect, it } from "vitest";
import type { Document } from "@tonycc/plan-editor";
import {
  WINDOW_CURTAIN_ID_PREFIX,
  buildPlanScene3DData,
  glbForwardAlignmentY,
  planPointTo3D,
  planRotationTo3D,
  resolveRoomMaterial,
  sliceWallWithOpenings,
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

describe("planScene3d", () => {
  it("maps 2D world coordinates and rotations accurately to Three.js space", () => {
    const pos = planPointTo3D(2500, 1500, 800);
    expect(pos).toEqual({ x: 2.5, y: 0.8, z: -1.5 });
    expect(planRotationTo3D(90)).toBeCloseTo(Math.PI / 2, 6);
    expect(planRotationTo3D(180)).toBeCloseTo(Math.PI, 6);
    expect(glbForwardAlignmentY("+Z")).toBeCloseTo(Math.PI, 6);
    expect(glbForwardAlignmentY("-Z")).toBe(0);
  });

  it("slices walls around windows and doors with sill and lintel blocks", () => {
    const sliced = sliceWallWithOpenings({
      wallId: "w1",
      structure: "load_bearing",
      ax: 0,
      ay: 0,
      bx: 4000,
      by: 0,
      thicknessMm: 200,
      bottomMm: 0,
      topMm: 2800,
      openings: [
        { id: "win1", kind: "window", startMm: 1000, endMm: 2500, sillMm: 900, headMm: 2200 },
      ],
    });

    // 左实墙 + 窗台墙 + 过梁墙 + 右实墙 = 4 块
    expect(sliced.boxes).toHaveLength(4);
    expect(sliced.openings).toHaveLength(1);
    expect(sliced.openings[0].width).toBeCloseTo(1.5, 5);
    expect(sliced.openings[0].height).toBeCloseTo(1.3, 5);
    expect(sliced.openings[0].center.x).toBeCloseTo(1.75, 5);
    expect(sliced.openings[0].center.y).toBeCloseTo(1.55, 5);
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

    // 虚墙 wv 不应生成任何实体墙块
    expect(data.wallBoxes.some((b) => b.wallId === "wv")).toBe(false);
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
});
