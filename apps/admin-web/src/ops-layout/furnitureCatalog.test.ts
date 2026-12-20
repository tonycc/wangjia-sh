import { catalogData } from "@tonycc/plan-editor";
import { describe, expect, it } from "vitest";
import { buildFurnitureCatalog } from "./furnitureCatalog";

describe("buildFurnitureCatalog", () => {
  it("leaves hidden categories out of the local fallback catalog", () => {
    const categories = catalogData.categories as Record<string, { hidden?: boolean }>;
    const hidden = Object.entries(categories).filter(([, category]) => category.hidden).map(([id]) => id);
    expect(hidden).toContain("bathtub");
    const ids = buildFurnitureCatalog().map((entry) => entry.semanticCategory);
    expect(ids).toContain("sofa");
    expect(ids.filter((id) => hidden.includes(id))).toEqual([]);
  });
});
