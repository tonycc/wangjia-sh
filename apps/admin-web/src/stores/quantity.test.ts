import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";

vi.mock("../quantity/quantityRepository", () => ({
  quantityRepository: {
    listSheets: vi.fn(),
    getSheet: vi.fn(),
    createOperationVersion: vi.fn(),
    updatePart: vi.fn(),
    compareOperations: vi.fn(),
    listExports: vi.fn(),
    createExport: vi.fn(),
    listSyncFailures: vi.fn(),
    retryFailure: vi.fn(),
    searchSkus: vi.fn(),
  },
}));

import { quantityRepository } from "../quantity/quantityRepository";
import { useQuantityStore } from "./quantity";

const detailWithPrices = {
  id: "quantity-sheet-001",
  project_code: "XM-20260618-001",
  name: "云栖样板间",
  status: "active",
  model_versions: [{ id: "model-v1", version_no: 1, model_key: "model", source_version: "v1", status: "completed" }],
  operation_versions: [{ id: "operation-v1", model_version_id: "model-v1", version_no: 1, status: "draft" }],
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

  it("loads sheets through the repository with selected filters", async () => {
    vi.mocked(quantityRepository.listSheets).mockResolvedValue({ total: 1, items: [{
      id: "quantity-sheet-001", project_code: "XM-20260618-001", name: "云栖样板间", status: "active",
      latest_model_version_no: 2, latest_operation_version_no: 2,
    }] });
    const store = useQuantityStore();

    await store.loadSheets({ keyword: "云栖", status: "active" });

    expect(quantityRepository.listSheets).toHaveBeenCalledWith({ keyword: "云栖", status: "active" });
    expect(store.sheets[0].project_code).toBe("XM-20260618-001");
  });

  it("loads through the repository and strips prices for a non-price reader", async () => {
    vi.mocked(quantityRepository.getSheet).mockResolvedValue(detailWithPrices);
    const store = useQuantityStore();

    await store.loadDetail("quantity-sheet-001", false);

    expect(quantityRepository.getSheet).toHaveBeenCalledWith("quantity-sheet-001", undefined);
    expect(store.currentSheet?.parts[0].unit_price).toBeUndefined();
    expect(store.currentSheet?.total_amount).toBeUndefined();
  });

  it("loads detail for an explicit operation version", async () => {
    vi.mocked(quantityRepository.getSheet).mockResolvedValue(detailWithPrices);
    const store = useQuantityStore();

    await store.loadDetail("quantity-sheet-001", true, "operation-v1");

    expect(quantityRepository.getSheet).toHaveBeenCalledWith("quantity-sheet-001", "operation-v1");
  });

  it("uses repository actions for write flows and SKU search", async () => {
    vi.mocked(quantityRepository.getSheet).mockResolvedValue(detailWithPrices);
    vi.mocked(quantityRepository.updatePart).mockResolvedValue(detailWithPrices.parts[0]);
    vi.mocked(quantityRepository.createExport).mockResolvedValue({
      id: "export-001", operation_version_id: "operation-v1", format: "excel", template: "simple", status: "pending", include_prices: false,
    });
    vi.mocked(quantityRepository.listExports).mockResolvedValue([]);
    vi.mocked(quantityRepository.listSyncFailures).mockResolvedValue([]);
    vi.mocked(quantityRepository.searchSkus).mockResolvedValue([{
      id: "sku-1", code: "PAINT-1", name: "暖白漆", brandName: "立邦", spec: "18L", unit: "桶", unitPrice: "368.00", priceListName: "运营价目表",
    }]);
    const store = useQuantityStore();

    await store.savePart("quantity-sheet-001", "operation-v1", "part-1", { notes: "复核" }, true);
    await store.requestExport("quantity-sheet-001", { operation_version_id: "operation-v1", format: "excel", template: "simple", include_prices: false });
    const skus = await store.searchSkus("暖白");

    expect(quantityRepository.updatePart).toHaveBeenCalledWith("quantity-sheet-001", "operation-v1", "part-1", { notes: "复核" });
    expect(quantityRepository.createExport).toHaveBeenCalled();
    expect(quantityRepository.searchSkus).toHaveBeenCalledWith("暖白");
    expect(skus[0].name).toBe("暖白漆");
  });
});
