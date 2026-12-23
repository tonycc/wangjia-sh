import type { components } from "@tonycc/api-client";
import { describe, expect, it } from "vitest";
import { createLayoutDraft, openLayoutDraft, type LayoutDraft } from "./draft";
import { clone } from "./internal/model";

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

const LEFT = { x: 3000, y: 3000 };
const RIGHT = { x: 9000, y: 3000 };

function create(keepEmptyRooms?: boolean) {
  const snapshot = twoBedroomSnapshot();
  return createLayoutDraft({
    snapshot, planId: "plan-1", name: "两居", saved: null, version: null, structureSnapshotId: snapshot.id, keepEmptyRooms,
  });
}

function floorIds(draft: LayoutDraft, point: { x: number; y: number }) {
  const room = draft.roomAt(point);
  return Object.entries(draft.document.furniture)
    .filter(([, item]) => item.elevation === undefined && draft.roomAt(item) === room)
    .map(([id]) => id);
}

const splitWall = (draft: LayoutDraft) => draft.wallAt({ x: 6000, y: 3000 })!;

/** 每种修改各一次；返回的函数执行后都应恰好多出一步。 */
const EDITS: Record<string, (draft: LayoutDraft, sofa: string, art: string) => unknown> = {
  改方案名: (draft) => draft.rename("我的家"),
  添加: (draft) => draft.add("chair", { x: 2000, y: 2000 }),
  添加墙饰: (draft) => draft.add("wall-lamp", { x: 6200, y: 1500 }),
  复制: (draft, sofa) => draft.duplicate(sofa),
  复制墙饰: (draft, _, art) => draft.duplicate(art),
  更换: (draft, sofa) => draft.replace(sofa, { categoryId: "desk" }),
  换成墙饰: (draft, sofa) => draft.replace(sofa, { categoryId: "wall-mirror" }),
  移动: (draft, sofa) => draft.move(sofa, 3400, 2600),
  移动墙饰: (draft, _, art) => draft.move(art, 5800, 2000),
  旋转: (draft, sofa) => draft.rotate(sofa, 90),
  缩放: (draft, sofa) => draft.scaleTo(sofa, 1800, 800),
  换尺码: (draft, sofa) => draft.setSize(sofa, 1700, 900, 700),
  换档: (draft, sofa) => draft.resize(sofa, -1),
  拉宽墙饰: (draft, _, art) => {
    const { x, y, width } = draft.document.furniture[art];
    draft.dragWallEdge(art, 1, width + 200, { x, y, width });
  },
  离地高度: (draft, _, art) => draft.setElevation(art, 1500),
  删除: (draft, sofa) => draft.remove(sofa),
  房间改名: (draft) => draft.renameRoom(draft.roomAt(LEFT)!, "书房", "study"),
  换墙面: (draft) => draft.setRoomWall(draft.roomAt(LEFT)!, "wall-tile-1"),
  画墙: (draft) => draft.addWall({ x: 0, y: 2600 }, { x: 6000, y: 2600 }),
  改墙厚: (draft) => draft.updateWall(splitWall(draft), { thickness: 240 }),
  移墙: (draft) => draft.moveWall(splitWall(draft), 500),
  移墙端点: (draft) => draft.moveWallEndpoint(splitWall(draft), "b", { x: 6000, y: 4000 }),
  拆墙: (draft) => draft.removeWall(splitWall(draft)),
};

function prepared(keepEmptyRooms?: boolean) {
  const draft = create(keepEmptyRooms);
  const sofa = draft.add("sofa", LEFT, { width: 2000, depth: 900 })!;
  const art = draft.add("wall-art", { x: 5800, y: 3000 })!;
  return { draft, sofa, art };
}

describe("撤销与重做", () => {
  for (const [name, edit] of Object.entries(EDITS)) {
    it(`${name}算一步，可撤销和重做`, () => {
      const { draft, sofa, art } = prepared();
      const before = clone(draft.document);
      const seed = clone(draft.seed());
      edit(draft, sofa, art);
      const after = clone(draft.document);
      expect(after).not.toEqual(before);

      expect(draft.undo()).toBe(true);
      expect(draft.document).toEqual(before);
      expect(draft.seed()).toEqual(seed);
      expect(draft.canRedo()).toBe(true);
      expect(draft.redo()).toBe(true);
      expect(draft.document).toEqual(after);
      expect(draft.canRedo()).toBe(false);

      // 只多出这一步，前面还有准备时的两步
      for (let i = 0; i < 3; i += 1) expect(draft.undo()).toBe(true);
      expect(draft.canUndo()).toBe(false);
    });
  }

  for (const keepEmptyRooms of [false, true]) {
    it(`连续修改后逐步还原（keepEmptyRooms: ${keepEmptyRooms}）`, () => {
      const { draft, sofa, art } = prepared(keepEmptyRooms);
      const states = [clone(draft.document)];
      const run = (change: () => unknown) => {
        const before = clone(draft.document);
        change();
        if (JSON.stringify(before) !== JSON.stringify(draft.document)) states.push(clone(draft.document));
      };
      for (const id of floorIds(draft, RIGHT)) run(() => draft.remove(id));
      for (const [name, edit] of Object.entries(EDITS)) {
        if (["删除", "拆墙", "换成墙饰"].includes(name)) continue;
        run(() => edit(draft, sofa, art));
      }
      run(() => draft.removeWall(draft.wallAt({ x: 3000, y: 2600 })!));
      for (const id of floorIds(draft, LEFT)) run(() => draft.remove(id));
      expect(states.length).toBeGreaterThan(20);
      expect(states.length).toBeLessThan(50);

      for (let i = states.length - 2; i >= 0; i -= 1) {
        expect(draft.undo()).toBe(true);
        expect(draft.document).toEqual(states[i]);
      }
      for (let i = 1; i < states.length; i += 1) {
        expect(draft.redo()).toBe(true);
        expect(draft.document).toEqual(states[i]);
      }
    });
  }

  it("一次拖动只算一步；没有实际变化的拖动不记录，也不影响重做", () => {
    const { draft, sofa } = prepared();
    const before = clone(draft.document);
    draft.beginChange();
    for (let i = 1; i <= 10; i += 1) draft.move(sofa, 3000 + i * 50, 3000);
    draft.endChange();
    expect(draft.undo()).toBe(true);
    expect(draft.document).toEqual(before);

    // 轻点家具：坐标只有浮点误差，来源标记由自动变为用户
    const auto = floorIds(draft, RIGHT)[0];
    const { x, y } = draft.document.furniture[auto];
    draft.beginChange();
    draft.move(auto, x + 1e-9, y);
    draft.endChange();
    expect(draft.canRedo()).toBe(true);
    draft.redo();
    expect(draft.document.furniture[sofa].x).toBe(3500);
  });

  it("拖动把房间清空时，补入的家具随这一步一起还原", () => {
    const draft = create();
    const [last, ...rest] = floorIds(draft, RIGHT);
    for (const id of rest) draft.remove(id);
    const before = clone(draft.document);
    draft.beginChange();
    draft.move(last, 8000, 3000);
    draft.move(last, 3000, 3000);
    draft.endChange();
    expect(floorIds(draft, RIGHT).length).toBeGreaterThan(0);
    draft.undo();
    expect(draft.document).toEqual(before);
  });

  it("撤销后再修改，不能重做；拖动途中撤销会还原这次拖动", () => {
    const { draft, sofa } = prepared();
    draft.move(sofa, 3400, 3000);
    draft.undo();
    draft.rename("我的家");
    expect(draft.canRedo()).toBe(false);
    expect(draft.redo()).toBe(false);

    draft.beginChange();
    draft.move(sofa, 2600, 3000);
    draft.undo();
    expect(draft.document.furniture[sofa].x).toBe(3000);
    expect(draft.document.name).toBe("我的家");
  });

  it("被拒绝或无效的修改不记录", () => {
    const draft = create();
    draft.rename("  ");
    draft.rename("两居");
    draft.setRoomWall(draft.roomAt(LEFT)!, "不存在的材质");
    draft.add("chair", { x: -3000, y: 0 });
    draft.moveWall(splitWall(draft), 9000);
    draft.remove("不存在");
    expect(draft.canUndo()).toBe(false);
    expect(draft.undo()).toBe(false);
  });

  it("最多保留 50 步", () => {
    const draft = create();
    for (let i = 1; i <= 60; i += 1) draft.rename(`方案 ${i}`);
    let steps = 0;
    while (draft.undo()) steps += 1;
    expect(steps).toBe(50);
    expect(draft.document.name).toBe("方案 10");
  });

  it("撤销变大后，再缩回时仍按原中心复位", () => {
    const draft = create();
    const desk = draft.add("desk", { x: 3000, y: 100 }, { width: 1000, depth: 600 })!;
    const placed = clone(draft.document.furniture[desk]);
    draft.scaleTo(desk, 1000, 1600, "free");
    const grown = clone(draft.document.furniture[desk]);
    draft.undo();
    draft.redo();
    expect(draft.document.furniture[desk]).toEqual(grown);
    draft.scaleTo(desk, 1000, 600, "free");
    expect(draft.document.furniture[desk]).toMatchObject({ x: placed.x, y: placed.y });
  });

  it("保存改变了画布时清空历史，未改变时保留", () => {
    const { draft, sofa } = prepared();
    draft.move(sofa, 3400, 3000);
    draft.undo();
    const unchanged = draft.commitPreview().preview;
    draft.acknowledge(1, unchanged);
    expect(draft.version).toBe(1);
    expect(draft.canUndo()).toBe(true);
    expect(draft.canRedo()).toBe(true);
    draft.redo();
    expect(draft.document.furniture[sofa].x).toBe(3400);

    const changed = clone(draft.commitPreview().preview);
    changed.furniture[sofa].x = 3200;
    draft.acknowledge(2, changed);
    expect(draft.canUndo()).toBe(false);
    expect(draft.canRedo()).toBe(false);
    expect(draft.document.furniture[sofa].x).toBe(3200);
  });
});

describe("keepEmptyRooms", () => {
  it("首次打开仍自动布置，之后删除或移走最后一件都不补家具", () => {
    const draft = create(true);
    const ids = floorIds(draft, RIGHT);
    expect(ids.length).toBeGreaterThan(0);
    const [last, ...rest] = ids;
    for (const id of rest) draft.remove(id);
    draft.move(last, LEFT.x, LEFT.y);
    expect(floorIds(draft, RIGHT)).toEqual([]);
    draft.undo();
    expect(floorIds(draft, RIGHT)).toEqual([last]);
    draft.remove(last);
    expect(floorIds(draft, RIGHT)).toEqual([]);
  });

  it("默认仍会补上一套", () => {
    const draft = create();
    for (const id of floorIds(draft, RIGHT)) draft.remove(id);
    expect(floorIds(draft, RIGHT).length).toBeGreaterThan(0);
  });
});

describe("openLayoutDraft", () => {
  it("原样打开：保留空房间、房间外的家具和旧版本的家具", () => {
    const draft = create(true);
    for (const id of floorIds(draft, RIGHT)) draft.remove(id);
    draft.addWall({ x: 0, y: 2600 }, { x: 6000, y: 2600 });
    draft.rename("我的家");
    const saved = clone(draft.document);
    saved.catalogVersion = "old";
    saved.generatorVersion = "old";
    saved.furniture.outside = { ...clone(Object.values(saved.furniture)[0]), x: -5000, y: -5000 };
    const source = clone(saved);

    const opened = openLayoutDraft({ document: saved, keepEmptyRooms: true });
    expect(opened.document).toEqual(source);
    expect(opened.structureSnapshotId).toBe(source.source.structureSnapshotId);
    expect(opened.canUndo()).toBe(false);
    expect(openLayoutDraft({ document: clone(opened.document), keepEmptyRooms: true }).document).toEqual(source);

    // 修改不影响传入的对象，撤销后与原方案一致
    opened.move("outside", 9000, 3000);
    opened.remove("outside");
    opened.rename("新名字");
    opened.removeWall(splitWall(opened));
    expect(saved).toEqual(source);
    while (opened.undo());
    expect(opened.document).toEqual(source);
  });

  it("未开启 keepEmptyRooms 时，清空旧版本方案的房间也能补上家具", () => {
    const document = clone(create().document);
    document.catalogVersion = "old";
    const opened = openLayoutDraft({ document });
    const left = floorIds(opened, LEFT);
    for (const id of floorIds(opened, RIGHT)) opened.remove(id);
    expect(floorIds(opened, RIGHT).length).toBeGreaterThan(0);
    expect(floorIds(opened, LEFT).sort()).toEqual(left.sort());
  });
});
