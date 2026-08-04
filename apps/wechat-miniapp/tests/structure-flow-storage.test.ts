import { beforeEach, describe, expect, it, vi } from "vitest";

import type { FloorPlanSearchResult, StructureSnapshot } from "../miniprogram/services/api";

const storage = new Map<string, unknown>();
vi.stubGlobal("wx", {
  getAccountInfoSync: vi.fn(() => ({ miniProgram: { envVersion: "develop" } })),
  getStorageSync: vi.fn((key: string) => storage.get(key) ?? ""),
  removeStorageSync: vi.fn((key: string) => storage.delete(key)),
  setStorageSync: vi.fn((key: string, value: unknown) => storage.set(key, value)),
});
const {
  clearSelectedStructureSnapshot,
  getSelectedStructureSnapshot,
  MINIAPP_STORAGE_KEYS,
  saveSelectedPlan,
  saveSelectedStructureSnapshot,
} = await import("../miniprogram/services/api");

const plan: FloorPlanSearchResult = {
  area_square_meters: 88,
  city: "深圳",
  community_name: "测试小区",
  name: "A 户型",
  plan_id: "plan-1",
  room_summary: "3室2厅",
  source: "kujiale",
};

const derivedSnapshot: StructureSnapshot = {
  edit_revision: 1,
  element_mesh_summary: [],
  floor_plan_snapshot_id: "floorplan-1",
  id: "derived-1",
  openings: [],
  rooms: [],
  source_structure_snapshot_id: "source-1",
  walls: [],
};

describe("selected structure snapshot flow storage", () => {
  beforeEach(() => {
    storage.clear();
  });

  it("stores the confirmed snapshot identity with its plan binding", () => {
    saveSelectedStructureSnapshot(plan.plan_id, derivedSnapshot);

    expect(getSelectedStructureSnapshot(plan.plan_id)).toEqual({
      edit_revision: 1,
      plan_id: "plan-1",
      source_structure_snapshot_id: "source-1",
      structure_snapshot_id: "derived-1",
    });
    expect(getSelectedStructureSnapshot("plan-2")).toBeNull();
  });

  it("clears the selected snapshot when the user selects a floorplan", () => {
    saveSelectedStructureSnapshot(plan.plan_id, derivedSnapshot);
    saveSelectedPlan({ ...plan, plan_id: "plan-2" });

    expect(storage.has(MINIAPP_STORAGE_KEYS.selectedStructureSnapshot)).toBe(false);
    expect(getSelectedStructureSnapshot()).toBeNull();
  });

  it("supports an explicit flow reset", () => {
    saveSelectedStructureSnapshot(plan.plan_id, derivedSnapshot);
    clearSelectedStructureSnapshot();

    expect(getSelectedStructureSnapshot()).toBeNull();
  });
});
