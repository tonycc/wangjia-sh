import { clone, createLayoutDraft, importStructure, type LayoutDraft } from "@tonycc/plan-editor";
import type { PlanDocument } from "../api/client";
import { SPECS, toSnapshot, type SpecKey } from "./samplePlans";

/** 首页的样板家随网站打包，不请求任何接口。 */
export function sampleHome(): LayoutDraft {
  const id = "sample-home";
  const draft = createLayoutDraft({
    snapshot: toSnapshot(id, SPECS.threePlus),
    planId: id,
    name: "样板家",
    saved: null,
    version: null,
    structureSnapshotId: id,
    keepEmptyRooms: true,
  });
  const room = (name: string) => Object.keys(draft.document.rooms).find((key) => draft.document.rooms[key].name === name)!;
  const first = (category: string) => Object.keys(draft.document.furniture).find((key) => draft.document.furniture[key].categoryId === category);
  draft.setRoomWall(room("客餐厅"), "wall-paint-beige");
  draft.setRoomWall(room("主卧"), "wall-wood-1");
  const sofa = first("sofa");
  if (sofa) draft.replace(sofa, { categoryId: "sofa", presetId: "style:sofa-corner", width: 2800, depth: 1700, height: 820 });
  const table = first("side-table");
  if (table) draft.remove(table);
  draft.add("plant", { x: 7600, y: 3400 }, { width: 700, depth: 700, height: 1580, presetId: "style:plant-large" });
  return draft;
}

/** 没有家具的样例户型图，用作找户型页的装饰。 */
export const sampleShell = (key: SpecKey): PlanDocument => clone(importStructure(toSnapshot(`sample-${key}`, SPECS[key]), key, "").document);
