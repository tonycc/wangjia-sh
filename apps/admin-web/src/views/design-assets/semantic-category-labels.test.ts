import { describe, expect, it } from "vitest";

import type { DesignAssetSemanticCategory } from "../../api/client";
import {
  layoutCategoryDisplayLabel,
  semanticCategoryDisplayLabel,
} from "./semantic-category-labels";

describe("semanticCategoryDisplayLabel", () => {
  it("keeps semantic label and appends layout category note", () => {
    const item: DesignAssetSemanticCategory = {
      code: "armchair",
      label: "单人沙发椅",
      layout_category: "chair",
      aliases: [],
      enabled: true,
      custom: true,
    };
    expect(semanticCategoryDisplayLabel(item)).toBe(
      "单人沙发椅 · 座椅（椅/凳/单人沙发椅）",
    );
  });

  it("distinguishes two categories that share the same layout_category", () => {
    const diningChair: DesignAssetSemanticCategory = {
      code: "dining_chair",
      label: "餐椅",
      layout_category: "chair",
      aliases: [],
      enabled: true,
      custom: true,
    };
    const loungeChair: DesignAssetSemanticCategory = {
      code: "lounge_chair",
      label: "休闲椅",
      layout_category: "chair",
      aliases: [],
      enabled: true,
      custom: true,
    };
    expect(semanticCategoryDisplayLabel(diningChair)).toContain("餐椅");
    expect(semanticCategoryDisplayLabel(loungeChair)).toContain("休闲椅");
    expect(semanticCategoryDisplayLabel(diningChair)).not.toBe(
      semanticCategoryDisplayLabel(loungeChair),
    );
  });

  it("falls back to label and slash-separated aliases", () => {
    const item: DesignAssetSemanticCategory = {
      code: "bookcase",
      label: "书架",
      layout_category: null,
      aliases: ["置物架", "bookcase"],
      enabled: true,
      custom: true,
    };
    expect(semanticCategoryDisplayLabel(item)).toBe("书架（置物架/bookcase）");
  });
});

describe("layoutCategoryDisplayLabel", () => {
  it("returns known layout labels", () => {
    expect(layoutCategoryDisplayLabel("tv_stand")).toBe("矮柜（电视柜/斗柜/地柜）");
  });
});
