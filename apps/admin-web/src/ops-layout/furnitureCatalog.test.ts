import { furnitureStyles } from "@tonycc/plan-editor";
import { describe, expect, it } from "vitest";
import type { PlanFurnitureCatalogItem } from "../api/planFurniture";
import { buildFurnitureCatalog, filterFurnitureCatalog } from "./furnitureCatalog";

const NEW_CATEGORIES = [
  "floor-lamp", "plant", "floor-air-conditioner", "air-purifier", "piano", "bay-cushion",
  "kitchen-island", "dishwasher", "bathtub", "treadmill", "water-heater", "wall-air-conditioner",
];

function builtin(semantic_category: string, space_group: string): PlanFurnitureCatalogItem {
  return {
    semantic_category, space_group, source_kind: "builtin", preset_id: `${semantic_category}-1`, name: semantic_category,
    width_mm: 1000, depth_mm: 500, height_mm: 800, resize_mode: "proportional",
  } as PlanFurnitureCatalogItem;
}

describe("buildFurnitureCatalog", () => {
  it("lists the new categories and every style in the local fallback catalog", () => {
    const entries = buildFurnitureCatalog();
    const ids = entries.map((entry) => entry.id);
    expect(ids).toEqual(expect.arrayContaining(NEW_CATEGORIES));
    expect(entries.filter((entry) => entry.presetId.startsWith("style:"))).toHaveLength(furnitureStyles.length);
    expect(new Set(ids).size).toBe(ids.length);
    expect(entries.find((entry) => entry.id === "bathtub")?.group).toBe("卫浴");
    expect(entries.find((entry) => entry.id === "wall-air-conditioner")?.resizeMode).toBe("free");
  });

  it("adds styles to the remote catalog right after their category", () => {
    const entries = buildFurnitureCatalog([builtin("sofa", "客厅"), builtin("coffee-table", "客厅"), builtin("chair", "餐厅")]);
    const ids = entries.map((entry) => entry.id);
    expect(ids.slice(0, 3)).toEqual(["sofa", "style:sofa-corner", "coffee-table"]);
    expect(ids.slice(ids.indexOf("chair"), ids.indexOf("chair") + 2)).toEqual(["chair", "style:bar-stool"]);
    // 办公椅属于书房分组，排在餐厅之后
    expect(entries.find((entry) => entry.id === "style:office-chair")?.group).toBe("书房");
    expect(ids.indexOf("style:office-chair")).toBeGreaterThan(ids.indexOf("style:bar-stool"));
    const corner = entries.find((entry) => entry.id === "style:sofa-corner")!;
    expect(corner).toMatchObject({ semanticCategory: "sofa", label: "转角沙发", defaultWidth: 2800, defaultDepth: 1700, defaultHeight: 820 });
    expect(corner.shapes.length).toBeGreaterThan(1);
    expect(filterFurnitureCatalog(entries, "全部", "转角").map((entry) => entry.id)).toEqual(["style:sofa-corner"]);
    // 品类不在目录中时不列出它的款式
    expect(ids).not.toContain("style:round-table");
  });
});
