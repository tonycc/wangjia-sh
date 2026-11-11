import { describe, expect, it } from "vitest";
import { filterCompanyRows, rollupProjectCounts, subtreeIds } from "./companyRows";

const rows = [
  { id: "hq", parentId: null, name: "总公司", projectCount: 1 },
  { id: "east", parentId: "hq", name: "华东", projectCount: 2 },
  { id: "shanghai", parentId: "east", name: "上海", projectCount: 3 },
  { id: "pudong", parentId: "shanghai", name: "浦东", projectCount: 4 },
];

describe("company rows", () => {
  it("keeps every ancestor when a nested company matches", () => {
    const visible = filterCompanyRows(rows, "浦东").map((row) => row.id);
    expect(visible).toEqual(["hq", "east", "shanghai", "pudong"]);
  });

  it("includes descendants when a parent name matches", () => {
    const visible = filterCompanyRows(rows, "华东").map((row) => row.id);
    expect(visible).toEqual(["hq", "east", "shanghai", "pudong"]);
  });

  it("counts projects in the company and its descendants", () => {
    const [headquarters] = rollupProjectCounts(rows);
    expect(headquarters?.projectCount).toBe(10);
    expect(rollupProjectCounts(rows).find((row) => row.id === "shanghai")?.projectCount).toBe(7);
  });

  it("collects the selected company and every company under it", () => {
    expect([...subtreeIds("east", rows)].sort()).toEqual(["east", "pudong", "shanghai"]);
  });
});
