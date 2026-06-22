import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";

vi.mock("../api/quantity", () => ({
  listQuantitySheets: vi.fn(),
  getQuantitySheet: vi.fn(),
  createQuantityOperationVersion: vi.fn(),
  updateQuantityPart: vi.fn(),
  compareQuantityOperations: vi.fn(),
  createQuantityExport: vi.fn(),
  retryQuantityFailure: vi.fn(),
}));

import {
  createQuantityOperationVersion,
  getQuantitySheet,
  listQuantitySheets,
} from "../api/quantity";
import { useQuantityStore } from "./quantity";

const detailWithPrices = {
  id: "sheet-1",
  project_code: "XM-001",
  name: "样板间",
  status: "active",
  model_versions: [{ id: "model-1", version_no: 1, model_key: "model", source_version: "v1", status: "completed" }],
  operation_versions: [{ id: "op-1", model_version_id: "model-1", version_no: 1, status: "draft" }],
  parts: [{
    id: "part-1", component_id: "component-1", code: "part", name: "地柜", quantity: "2",
    unit: "套", material_tag: "wood", unit_price: "99.00", subtotal: "198.00", price_list_name: "运营价目表",
  }],
  total_amount: "198.00",
};

describe("quantity store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("loads quantity sheets with the selected filters", async () => {
    vi.mocked(listQuantitySheets).mockResolvedValue({ total: 1, items: [{
      id: "sheet-1", project_code: "XM-001", name: "样板间", status: "active",
      latest_model_version_no: 1, latest_operation_version_no: 1,
    }] });
    const store = useQuantityStore();

    await store.loadSheets({ keyword: "样板", status: "active" });

    expect(listQuantitySheets).toHaveBeenCalledWith({ keyword: "样板", status: "active" });
    expect(store.sheets[0].project_code).toBe("XM-001");
  });

  it("loads the version tree and strips prices for a non-price reader", async () => {
    vi.mocked(getQuantitySheet).mockResolvedValue(detailWithPrices);
    const store = useQuantityStore();

    await store.loadDetail("sheet-1", false);

    expect(store.currentSheet?.model_versions).toHaveLength(1);
    expect(store.currentSheet?.operation_versions[0].id).toBe("op-1");
    expect(store.currentSheet?.parts[0].unit_price).toBeUndefined();
    expect(store.currentSheet?.total_amount).toBeUndefined();
  });

  it("refreshes the sheet after creating an operation version", async () => {
    vi.mocked(createQuantityOperationVersion).mockResolvedValue({
      id: "op-2", model_version_id: "model-1", version_no: 2, status: "draft",
    });
    vi.mocked(getQuantitySheet).mockResolvedValue(detailWithPrices);
    const store = useQuantityStore();

    await store.createOperationVersion("sheet-1", { model_version_id: "model-1", source_operation_version_id: "op-1" }, true);

    expect(createQuantityOperationVersion).toHaveBeenCalled();
    expect(getQuantitySheet).toHaveBeenCalledWith("sheet-1");
  });
});
