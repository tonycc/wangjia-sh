import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { clone } from "./internal/model";
import { createLayoutDraft } from "./draft";
import { regions } from "./internal/projection";
import { wallFinishes } from "./internal/wall-finish";

type StructureSnapshot = components["schemas"]["StructureSnapshot"];

function loop(points: number[][]) {
  return {
    curves: points.map(([x, y], index) => ({
      p0: { x, y },
      p1: {
        x: points[(index + 1) % points.length][0],
        y: points[(index + 1) % points.length][1],
      },
    })),
  };
}

function walls(points: number[][], prefix: string) {
  return loop(points).curves.map((location, index) => ({
    id: `${prefix}${index}`,
    location,
    thickness: 200,
  }));
}

function twoBedroomSnapshot(): StructureSnapshot {
  return {
    id: "00000000-0000-4000-8000-000000000001",
    floor_plan_snapshot_id: "00000000-0000-4000-8000-000000000002",
    rooms: [
      {
        id: "left",
        roomName: "左卧",
        roomType: "bedroom",
        roomContour: loop([[100, 100], [5900, 100], [5900, 5900], [100, 5900]]),
      },
      {
        id: "right",
        roomName: "右卧",
        roomType: "bedroom",
        roomContour: loop([[6100, 100], [11900, 100], [11900, 5900], [6100, 5900]]),
      },
    ],
    walls: [
      ...walls([[0, 0], [12000, 0], [12000, 6000], [0, 6000]], "outline"),
      { id: "split", location: { p0: { x: 6000, y: 0 }, p1: { x: 6000, y: 6000 } }, thickness: 200 },
    ],
    openings: [],
    element_mesh_summary: [],
  };
}

function open(saved: components["schemas"]["PlanLayoutSeed"] | null = null, version: number | null = null) {
  return createLayoutDraft({
    snapshot: twoBedroomSnapshot(),
    planId: "plan-1",
    name: "两居",
    saved,
    version,
    structureSnapshotId: "00000000-0000-4000-8000-000000000001",
  });
}

function idsIn(draft: ReturnType<typeof open>, point: { x: number; y: number }) {
  const roomId = draft.roomAt(point);
  return Object.entries(draft.document.furniture)
    .filter(([, item]) => draft.roomAt(item) === roomId)
    .map(([id]) => id);
}

/** 房间内的落地家具。 */
function floorIdsIn(draft: ReturnType<typeof open>, point: { x: number; y: number }) {
  return idsIn(draft, point).filter((id) => draft.document.furniture[id].elevation === undefined);
}

describe("LayoutDraft", () => {
  it("saves the whole plan furniture on seed, including untouched rooms", () => {
    const draft = open();
    const leftIds = idsIn(draft, { x: 3000, y: 3000 });
    const rightIds = idsIn(draft, { x: 9000, y: 3000 });
    expect(leftIds.length).toBeGreaterThan(0);
    expect(rightIds.length).toBeGreaterThan(0);

    const moved = draft.document.furniture[leftIds[0]];
    const beforeX = moved.x;
    draft.move(leftIds[0], beforeX + 30, moved.y);
    const seeded = draft.seed().furniture;

    expect(Object.keys(seeded).sort()).toEqual(Object.keys(draft.document.furniture).sort());
    expect(seeded[leftIds[0]].origin).toBe("user");
    expect(seeded[leftIds[0]].x).toBe(beforeX + 30);
    for (const id of rightIds) expect(seeded[id]).toBeDefined();
  });

  it("keeps a saved room and refills a room after its last piece is removed", () => {
    const piece = {
      categoryId: "bed",
      presetId: "bed-1",
      x: 3000,
      y: 3000,
      rotation: 0,
      width: 1500,
      depth: 2000,
      height: 900,
      locked: false,
      origin: "auto" as const,
    };
    const draft = open({
      schemaVersion: 1,
      catalogVersion: "1",
      generatorVersion: "1",
      furniture: { "seed-left": piece },
    }, 4);

    expect(draft.version).toBe(4);
    expect(draft.seedDisposition).toBe("applied");
    expect(draft.document.furniture["seed-left"]).toEqual(piece);
    expect(idsIn(draft, { x: 3000, y: 3000 })).toEqual(["seed-left"]);

    draft.remove("seed-left");

    expect(draft.document.furniture["seed-left"]).toBeUndefined();
    expect(idsIn(draft, { x: 3000, y: 3000 }).length).toBeGreaterThan(0);
    expect(idsIn(draft, { x: 3000, y: 3000 })).not.toContain("seed-left");
    expect(Object.keys(draft.seed().furniture).length).toBeGreaterThan(0);
  });

  it("commitPreview does not change the canvas and snapshots the full plan", () => {
    const draft = open();
    const leftIds = idsIn(draft, { x: 3000, y: 3000 });
    draft.rotate(leftIds[0], 90);
    const before = JSON.stringify(draft.document);
    const committed = draft.commitPreview();

    expect(JSON.stringify(draft.document)).toBe(before);
    expect(Object.keys(committed.seed.furniture).sort()).toEqual(Object.keys(draft.document.furniture).sort());
    expect(committed.seed.furniture[leftIds[0]].rotation).toBe(draft.document.furniture[leftIds[0]].rotation);
    expect(committed.preview.furniture[leftIds[0]].rotation).toBe(draft.document.furniture[leftIds[0]].rotation);
  });

  it("scales furniture proportionally with scaleTo", () => {
    const draft = open();
    const leftIds = idsIn(draft, { x: 3000, y: 3000 });
    const id = leftIds[0];
    const start = draft.document.furniture[id];
    const startWidth = start.width;
    const startDepth = start.depth;
    const ratio = startWidth / startDepth;
    draft.scaleTo(id, startWidth * 1.5, startDepth * 1.5);
    const scaled = draft.document.furniture[id];
    expect(scaled.width / scaled.depth).toBeCloseTo(ratio, 2);
    expect(scaled.width).toBeGreaterThan(startWidth);
    expect(scaled.origin).toBe("user");
  });

  it("scales thin furniture without inflating it, and lets it shrink back", () => {
    const draft = open();
    const id = draft.add("storage-cabinet", { x: 3000, y: 3000 }, { width: 900, depth: 40, height: 600 })!;
    const size = () => [draft.document.furniture[id].width, draft.document.furniture[id].depth];
    expect(draft.minSize(id)).toEqual({ width: 200, depth: 40 });
    draft.scaleTo(id, 990, 44);
    expect(size()).toEqual([990, 44]);
    draft.scaleTo(id, 891, 39.6);
    expect(size()).toEqual([900, 40]);
    draft.scaleTo(id, 900, 300, "free");
    draft.scaleTo(id, 100, 10, "free");
    expect(size()).toEqual([200, 40]);
  });

  it("keeps the 200 mm floor for regular furniture and resets it after a replacement", () => {
    const draft = open();
    const id = draft.add("storage-cabinet", { x: 3000, y: 3000 }, { width: 900, depth: 40, height: 600, presetId: "thin" })!;
    draft.minSize(id);
    draft.replace(id, { categoryId: "storage-cabinet", presetId: "regular", width: 800, depth: 400, height: 900 });
    expect(draft.minSize(id)).toEqual({ width: 200, depth: 200 });
    draft.scaleTo(id, 80, 40);
    expect([draft.document.furniture[id].width, draft.document.furniture[id].depth]).toEqual([400, 200]);
  });

  it("grows and shrinks by footprint area, not catalog array order", () => {
    const draft = open();
    const leftIds = idsIn(draft, { x: 3000, y: 3000 });
    const id = leftIds.find((itemId) => draft.document.furniture[itemId].categoryId === "bed") ?? leftIds[0];
    const options = draft.sizeOptions(id);
    expect(options.length).toBeGreaterThan(1);
    for (let i = 1; i < options.length; i += 1) {
      expect(options[i].width * options[i].depth).toBeGreaterThanOrEqual(options[i - 1].width * options[i - 1].depth);
    }

    const start = draft.document.furniture[id];
    const startIndex = options.findIndex((size) => size.width === start.width && size.depth === start.depth);
    expect(startIndex).toBeGreaterThanOrEqual(0);

    if (startIndex < options.length - 1) {
      const beforeArea = start.width * start.depth;
      draft.resize(id, 1);
      const grown = draft.document.furniture[id];
      expect(grown.width * grown.depth).toBeGreaterThan(beforeArea);
      expect(grown.origin).toBe("user");
      draft.resize(id, -1);
      expect(draft.document.furniture[id].width).toBe(options[startIndex].width);
      expect(draft.document.furniture[id].depth).toBe(options[startIndex].depth);
    } else {
      const beforeArea = start.width * start.depth;
      draft.resize(id, -1);
      const shrunk = draft.document.furniture[id];
      expect(shrunk.width * shrunk.depth).toBeLessThan(beforeArea);
    }
  });

  it("refills a room after its only piece is dragged into the other room", () => {
    const draft = open({
      schemaVersion: 1,
      catalogVersion: "1",
      generatorVersion: "1",
      furniture: {
        "seed-left": {
          categoryId: "bed",
          presetId: "bed-1",
          x: 3000,
          y: 3000,
          rotation: 0,
          width: 1500,
          depth: 2000,
          height: 900,
          locked: false,
          origin: "auto",
        },
      },
    }, 1);

    draft.move("seed-left", 9000, 3000);

    const seeded = draft.seed().furniture;
    expect(seeded["seed-left"].x).toBe(9000);
    expect(seeded["seed-left"].origin).toBe("user");
    const refilled = idsIn(draft, { x: 3000, y: 3000 });
    expect(refilled.length).toBeGreaterThan(0);
    for (const id of refilled) expect(seeded[id]).toBeDefined();
  });

  it("adds furniture inside a room with defaults and persists in seed and commitPreview", () => {
    const draft = open();
    const beforeCount = Object.keys(draft.document.furniture).length;

    const id = draft.add("nightstand", { x: 2500.4, y: 2600.6 });
    expect(id).toBeTruthy();
    const added = draft.document.furniture[id!];
    expect(added).toEqual({
      categoryId: "nightstand",
      presetId: "nightstand-1",
      x: 2500,
      y: 2601,
      rotation: 0,
      width: 500,
      depth: 450,
      height: 500,
      locked: false,
      origin: "user",
    });
    expect(Object.keys(draft.document.furniture).length).toBe(beforeCount + 1);

    const committed = draft.commitPreview();
    expect(committed.seed.furniture[id!]).toEqual(added);
    expect(committed.preview.furniture[id!]).toEqual(added);
  });

  it("rejects adding furniture outside rooms or with invalid category/coordinates", () => {
    const draft = open();
    const before = JSON.stringify(draft.document.furniture);

    expect(draft.add("nightstand", { x: -500, y: -500 })).toBeNull();
    expect(draft.add("unknown-category", { x: 3000, y: 3000 })).toBeNull();
    expect(draft.add("nightstand", { x: Number.NaN, y: 3000 })).toBeNull();
    expect(JSON.stringify(draft.document.furniture)).toBe(before);
  });

  it("duplicates furniture inside the room and rejects duplicating outside furniture", () => {
    const draft = open();
    const addedId = draft.add("desk", { x: 3000, y: 3000 }, { width: 1000, depth: 600, rotation: 90 });
    expect(addedId).toBeTruthy();

    const copyId = draft.duplicate(addedId!);
    expect(copyId).toBeTruthy();
    expect(copyId).not.toBe(addedId);
    const copy = draft.document.furniture[copyId!];
    expect(copy.categoryId).toBe("desk");
    expect(copy.width).toBe(1000);
    expect(copy.depth).toBe(600);
    expect(copy.rotation).toBe(90);
    expect(copy.origin).toBe("user");
    expect(draft.roomAt(copy)).toBe(draft.roomAt({ x: 3000, y: 3000 }));
    expect(copy.x !== 3000 || copy.y !== 3000).toBe(true);

    Object.assign(draft.document.furniture[addedId!], { x: -2000, y: -2000 });
    expect(draft.duplicate(addedId!)).toBeNull();
  });

  it("renames a room, persists only changed rooms in seed, and restores on reopen", () => {
    const draft = open();
    const leftRoomId = draft.roomAt({ x: 3000, y: 3000 });
    expect(leftRoomId).toBeTruthy();
    expect(draft.seed().rooms).toBeUndefined();

    draft.renameRoom(leftRoomId!, "书房", "study");
    expect(draft.document.rooms[leftRoomId!].name).toBe("书房");
    expect(draft.document.rooms[leftRoomId!].type).toBe("study");

    const savedSeed = draft.seed();
    expect(savedSeed.rooms).toEqual({
      [leftRoomId!]: { name: "书房", type: "study" },
    });

    const reopened = open(savedSeed);
    expect(reopened.document.rooms[leftRoomId!].name).toBe("书房");
    expect(reopened.document.rooms[leftRoomId!].type).toBe("study");

    // 清空该房间后，自动布局按新的 study 用途重新放置书房家具
    for (const id of idsIn(reopened, { x: 3000, y: 3000 })) {
      reopened.remove(id);
    }
    const refilledCategories = idsIn(reopened, { x: 3000, y: 3000 }).map(
      (id) => reopened.document.furniture[id].categoryId,
    );
    expect(refilledCategories).toContain("desk");
  });

  it("更换整间房墙面：只保存改过的房间，重新打开后保留，恢复默认后不再写入", () => {
    const draft = open();
    const left = draft.roomAt({ x: 3000, y: 3000 })!, right = draft.roomAt({ x: 9000, y: 3000 })!;
    draft.setRoomWall(left, "wall-tile-1");
    draft.setRoomWall(right, "不存在的材质");
    expect(draft.document.rooms[right]).not.toHaveProperty("wallMaterialId");
    expect(draft.seed().rooms).toEqual({ [left]: { name: "左卧", type: "bedroom", wallMaterialId: "wall-tile-1" } });
    expect(draft.seed().structure).toBeUndefined();

    // 清空家具触发重新布局，材质不丢
    for (const id of idsIn(draft, { x: 3000, y: 3000 })) draft.remove(id);
    expect(draft.document.rooms[left].wallMaterialId).toBe("wall-tile-1");
    const { seed, preview } = draft.commitPreview();
    expect(preview.rooms[left].wallMaterialId).toBe("wall-tile-1");

    const reopened = open(seed);
    expect(reopened.document.rooms[left].wallMaterialId).toBe("wall-tile-1");
    expect(reopened.seed().rooms).toEqual(seed.rooms);
    reopened.renameRoom(left, "书房", "study");
    expect(reopened.document.rooms[left].wallMaterialId).toBe("wall-tile-1");
    reopened.renameRoom(left, "左卧", "bedroom");
    reopened.setRoomWall(left, null);
    expect(reopened.seed().rooms).toBeUndefined();
    expect(reopened.document.rooms[left]).not.toHaveProperty("wallMaterialId");
  });

  it("保留不认识的墙面材质，以便以后增加", () => {
    const room = open().roomAt({ x: 3000, y: 3000 })!;
    const rooms = { [room]: { name: "左卧", type: "bedroom", wallMaterialId: "wall-future" } };
    expect(open({ ...open().seed(), rooms }).seed().rooms).toEqual(rooms);
  });

  it("运营端返回的空值按未设置处理，保存后可继续更换墙面", () => {
    const room = open().roomAt({ x: 3000, y: 3000 })!;
    const draft = open({ ...open().seed(), rooms: { [room]: { name: "书房", type: "study", wallMaterialId: null } } }, 1);
    expect(draft.seed().rooms).toEqual({ [room]: { name: "书房", type: "study" } });
    draft.setRoomWall(room, "wall-tile-1");
    draft.acknowledge(2, draft.commitPreview().preview);
    expect(draft.document.rooms[room].wallMaterialId).toBe("wall-tile-1");
    draft.setRoomWall(room, "wall-wood-1");
    expect(draft.seed().rooms![room].wallMaterialId).toBe("wall-wood-1");
  });

  it("单面背景墙护墙格栅：支持保存回显、撤销重做与改墙后自动映射及清理", () => {
    const draft = open();
    const left = draft.roomAt({ x: 3000, y: 3000 })!;
    const leftFinishes = wallFinishes(draft.document, regions(draft.document)).filter((f) => f.roomId === left);
    // 找左卧的北墙（朝南 inward.y < -0.9）
    const northFinish = leftFinishes.find((f) => f.inward.y < -0.9 && f.faceKey)!;
    const northFaceKey = northFinish.faceKey!;

    draft.setRoomWall(left, "wall-paint-beige");
    draft.setWallFace(left, northFaceKey, "wall-grille-1");
    expect(draft.document.rooms[left].wallFaceMaterials).toEqual({ [northFaceKey]: "wall-grille-1" });
    expect(draft.seed().rooms?.[left]).toEqual({
      name: "左卧",
      type: "bedroom",
      wallMaterialId: "wall-paint-beige",
      wallFaceMaterials: { [northFaceKey]: "wall-grille-1" },
    });
    expect(draft.seed().structure).toBeUndefined();

    // 重新打开种子，单面墙材质完整保留
    const reopened = open(draft.seed());
    expect(reopened.document.rooms[left].wallFaceMaterials).toEqual({ [northFaceKey]: "wall-grille-1" });

    // 撤销与重做
    expect(draft.undo()).toBe(true);
    expect(draft.document.rooms[left].wallFaceMaterials).toBeUndefined();
    expect(draft.redo()).toBe(true);
    expect(draft.document.rooms[left].wallFaceMaterials).toEqual({ [northFaceKey]: "wall-grille-1" });

    // 清除单面覆盖恢复跟随房间
    draft.setWallFace(left, northFaceKey, null);
    expect(draft.document.rooms[left].wallFaceMaterials).toBeUndefined();
    expect(draft.seed().rooms?.[left]).toEqual({
      name: "左卧",
      type: "bedroom",
      wallMaterialId: "wall-paint-beige",
    });

    // 重新设回护墙格栅，然后在房间内加一堵 T 字隔墙拆分北墙，确认新拆出的北墙段继承护墙格栅
    draft.setWallFace(left, northFaceKey, "wall-grille-2");
    const added = draft.addWall({ x: 2000, y: 0 }, { x: 2000, y: 6000 });
    expect(added).toBeTruthy();
    const mapped = draft.document.rooms[left].wallFaceMaterials;
    expect(mapped && Object.values(mapped).includes("wall-grille-2")).toBe(true);

    // 拆除中间隔墙，若墙面已不存在则自动清理失效键
    const midFinish = wallFinishes(draft.document, regions(draft.document)).find(
      (f) => f.roomId === left && f.inward.x < -0.9 && f.wallId && f.faceKey,
    )!;
    draft.setWallFace(left, midFinish.faceKey!, "wall-grille-1");
    expect(draft.removeWall(midFinish.wallId!)).toBe(true);
    expect(draft.document.rooms[left].wallFaceMaterials?.[midFinish.faceKey!]).toBeUndefined();
  });

  it("replaces furniture in place preserving position and rotation and supports undo", () => {
    const draft = open();
    const addedId = draft.add("sofa", { x: 3000, y: 3000 }, {
      width: 2200,
      depth: 950,
      height: 800,
      rotation: 90,
      presetId: "sofa-1",
    });
    expect(addedId).toBeTruthy();

    const changed = draft.replace(addedId!, {
      categoryId: "sofa",
      presetId: "custom:PF-SOFA-L",
      width: 2800,
      depth: 1750,
      height: 850,
    });
    expect(changed).toBe(true);

    const replaced = draft.document.furniture[addedId!];
    expect(replaced.x).toBe(3000);
    expect(replaced.y).toBe(3000);
    expect(replaced.rotation).toBe(90);
    expect(replaced.presetId).toBe("custom:PF-SOFA-L");
    expect(replaced.width).toBe(2800);
    expect(replaced.depth).toBe(1750);
    expect(replaced.height).toBe(850);
    expect(replaced.origin).toBe("user");

    // 重复替换为完全相同的目标返回 false
    expect(
      draft.replace(addedId!, {
        categoryId: "sofa",
        presetId: "custom:PF-SOFA-L",
        width: 2800,
        depth: 1750,
        height: 850,
      }),
    ).toBe(false);

    // 撤销恢复替换前款式与尺寸
    expect(draft.canUndo()).toBe(true);
    expect(draft.undo()).toBe(true);
    const restored = draft.document.furniture[addedId!];
    expect(restored.presetId).toBe("sofa-1");
    expect(restored.width).toBe(2200);
    expect(restored.depth).toBe(950);
    expect(restored.height).toBe(800);
  });

  it("撤销改墙时还原被这次改墙清掉的房间属性", () => {
    const draft = open();
    const left = draft.roomAt({ x: 3000, y: 3000 })!;
    draft.setRoomWall(left, "wall-tile-1");
    const before = clone(draft.document.rooms);
    // 新墙穿过房间的定位点
    const { anchor } = draft.document.rooms[left];
    expect(draft.addWall({ x: anchor.x, y: 0 }, { x: anchor.x, y: 6000 })).toBeTruthy();
    expect(Object.values(draft.document.rooms).some((room) => room.wallMaterialId)).toBe(false);
    expect(draft.undo()).toBe(true);
    expect(draft.document.rooms).toEqual(before);
  });

  it("自动补齐房间时保留房间外的家具", () => {
    const draft = open();
    const sofa = draft.add("sofa", { x: 3000, y: 3000 })!;
    Object.assign(draft.document.furniture[sofa], { x: -3000, y: 3000 });
    for (const id of floorIdsIn(draft, { x: 9000, y: 3000 })) draft.remove(id);
    expect(floorIdsIn(draft, { x: 9000, y: 3000 }).length).toBeGreaterThan(0);
    expect(draft.document.furniture[sofa]).toMatchObject({ categoryId: "sofa", x: -3000 });

    // 自动布置的家具移出后，补入的同类家具不能顶掉它
    const auto = open();
    const [first, ...others] = floorIdsIn(auto, { x: 9000, y: 3000 });
    Object.assign(auto.document.furniture[first], { x: -3000, y: 3000, origin: "user" });
    for (const id of others) auto.remove(id);
    expect(auto.document.furniture[first]).toMatchObject({ x: -3000, y: 3000 });
    expect(floorIdsIn(auto, { x: 9000, y: 3000 }).length).toBeGreaterThan(0);
  });

  it("重新生成布局会按当前房间用途重排全部家具，保留墙面材质，且支持撤销与重做", () => {
    const draft = open();
    const left = draft.roomAt({ x: 3000, y: 3000 })!;
    draft.setRoomWall(left, "wall-paint-beige");
    draft.renameRoom(left, "书房", "study");
    const manual = draft.add("sofa", { x: 3000, y: 3000 })!;
    const beforeIds = Object.keys(draft.document.furniture).sort();

    draft.regenerateLayout();
    expect(draft.document.furniture[manual]).toBeUndefined();
    expect(draft.document.rooms[left]).toMatchObject({ name: "书房", type: "study", wallMaterialId: "wall-paint-beige" });
    expect(Object.values(draft.document.furniture).some((f) => f.categoryId === "desk")).toBe(true);

    expect(draft.undo()).toBe(true);
    expect(Object.keys(draft.document.furniture).sort()).toEqual(beforeIds);
    expect(draft.redo()).toBe(true);
    expect(draft.document.furniture[manual]).toBeUndefined();
  });
});
