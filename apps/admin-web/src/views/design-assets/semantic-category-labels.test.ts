import { describe, expect, it } from "vitest";

import type { DesignAssetSemanticCategory } from "../../api/client";
import {
  filterSemanticCategories,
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

  it("uses the category label for a built-in same-code projection", () => {
    const item: DesignAssetSemanticCategory = {
      code: "desk",
      label: "书桌",
      layout_category: "desk",
      aliases: [],
      enabled: true,
      custom: false,
    };
    expect(semanticCategoryDisplayLabel(item)).toBe("书桌");
  });
});

describe("layoutCategoryDisplayLabel", () => {
  it("returns known layout labels", () => {
    expect(layoutCategoryDisplayLabel("tv_stand")).toBe("矮柜（电视柜/斗柜/地柜）");
  });
});

describe("filterSemanticCategories", () => {
  const categories: DesignAssetSemanticCategory[] = [
    {
      code: "desk",
      label: "书桌",
      layout_category: "desk",
      aliases: ["study-table"],
      enabled: true,
      custom: false,
      recommended_contexts: [
        {
          room_type_code: "study",
          room_type_label: "书房",
          zone_type_code: "office",
          zone_type_label: "办公区",
          priority: 10,
        },
      ],
    },
    {
      code: "sofa",
      label: "沙发",
      layout_category: "sofa",
      aliases: [],
      enabled: true,
      custom: false,
      recommended_contexts: [
        {
          room_type_code: "living",
          room_type_label: "客厅",
          zone_type_code: "meeting",
          zone_type_label: "会客区",
          priority: 10,
        },
      ],
    },
    {
      code: "multi-context",
      label: "多空间类别",
      layout_category: null,
      aliases: [],
      enabled: true,
      custom: false,
      recommended_contexts: [
        {
          room_type_code: "study",
          room_type_label: "书房",
          zone_type_code: "office",
          zone_type_label: "办公区",
          priority: 10,
        },
        {
          room_type_code: "living",
          room_type_label: "客厅",
          zone_type_code: "meeting",
          zone_type_label: "会客区",
          priority: 20,
        },
      ],
    },
  ];

  it("filters by recommended room and zone while retaining the selected item", () => {
    expect(
      filterSemanticCategories(categories, { roomTypeCode: "study" }).map((item) => item.code),
    ).toEqual(["desk", "multi-context"]);
    expect(filterSemanticCategories(categories, { zoneTypeCode: "office" })[0].code).toBe("desk");
    expect(
      filterSemanticCategories(categories, { roomTypeCode: "study", selectedCode: "sofa" })
        .map((item) => item.code),
    ).toEqual(["sofa", "desk", "multi-context"]);
  });

  it("searches aliases without changing the selected business value", () => {
    expect(filterSemanticCategories(categories, { keyword: "study-table" })[0].code).toBe("desk");
  });

  it("requires room and zone filters to match one recommendation pair", () => {
    expect(
      filterSemanticCategories(categories, { roomTypeCode: "study", zoneTypeCode: "meeting" }),
    ).toEqual([]);
    expect(
      filterSemanticCategories(categories, { roomTypeCode: "study", zoneTypeCode: "office" })
        .map((item) => item.code),
    ).toEqual(["desk", "multi-context"]);
  });
});
