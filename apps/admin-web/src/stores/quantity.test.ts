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
    listSyncRecords: vi.fn(),
    getSyncRecord: vi.fn(),
  },
}));

vi.mock("../quantity/syncRecordRepository", () => ({
  syncRecordRepository: {
    listSyncRecords: vi.fn(),
    getSyncRecord: vi.fn(),
  },
}));

import { quantityRepository } from "../quantity/quantityRepository";
import { syncRecordRepository } from "../quantity/syncRecordRepository";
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
    project_product_id: "project-product-1", project_product_code: "ST-03", catalog_code: "P-001", product_name: "项目地柜",
  }],
  total_amount: "198.00",
};

describe("quantity store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.clearAllMocks();
  });

  it("ignores an earlier detail response after switching sheets", async () => {
    let resolveOld!: (value: typeof detailWithPrices) => void;
    vi.mocked(quantityRepository.getSheet).mockReturnValueOnce(new Promise((resolve) => { resolveOld = resolve; }));
    const store = useQuantityStore();
    const oldRequest = store.loadDetail("old", true);
    vi.mocked(quantityRepository.getSheet).mockResolvedValueOnce({ ...detailWithPrices, id: "new" });
    await store.loadDetail("new", true);
    resolveOld(detailWithPrices);
    await oldRequest;
    expect(store.currentSheet?.id).toBe("new");
    expect(store.detailLoading).toBe(false);
  });

  it("loads sheets through the repository with selected filters", async () => {
    vi.mocked(quantityRepository.listSheets).mockResolvedValue({ total: 1, items: [{
      id: "quantity-sheet-001", project_code: "XM-20260618-001", name: "云栖样板间", status: "active",
      latest_model_version_no: 2, latest_operation_version_no: 2,
      part_count: 3, matched_part_count: 2, unmatched_part_count: 1, match_rate: 67,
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
    expect(store.currentSheet?.parts[0]).toMatchObject({
      project_product_id: "project-product-1", project_product_code: "ST-03", catalog_code: "P-001", product_name: "项目地柜",
    });
  });

  it("loads detail for an explicit operation version", async () => {
    vi.mocked(quantityRepository.getSheet).mockResolvedValue(detailWithPrices);
    const store = useQuantityStore();

    await store.loadDetail("quantity-sheet-001", true, "operation-v1");

    expect(quantityRepository.getSheet).toHaveBeenCalledWith("quantity-sheet-001", "operation-v1");
  });

  it("uses repository actions for write flows", async () => {
    vi.mocked(quantityRepository.getSheet).mockResolvedValue(detailWithPrices);
    vi.mocked(quantityRepository.updatePart).mockResolvedValue(detailWithPrices.parts[0]);
    vi.mocked(quantityRepository.createExport).mockResolvedValue({
      id: "export-001", operation_version_id: "operation-v1", format: "excel", template: "simple", status: "pending", include_prices: false,
    });
    vi.mocked(quantityRepository.listExports).mockResolvedValue([]);
    const store = useQuantityStore();

    await store.savePart("quantity-sheet-001", "operation-v1", "part-1", { notes: "复核" }, true);
    await store.requestExport("quantity-sheet-001", { operation_version_id: "operation-v1", format: "excel", template: "simple", include_prices: false });

    expect(quantityRepository.updatePart).toHaveBeenCalledWith("quantity-sheet-001", "operation-v1", "part-1", { notes: "复核" });
    expect(quantityRepository.createExport).toHaveBeenCalled();
  });

  it("loads sync records through the repository", async () => {
    vi.mocked(syncRecordRepository.listSyncRecords).mockResolvedValue({
      total: 2,
      items: [
        {
          id: "sync-001",
          project_code: "XM-20260618-001",
          sheet_id: "quantity-sheet-001",
          status: "success",
          model_source_version: "2026.06.18",
          component_count: 12,
          face_count: 28,
          part_count: 3,
          duration_ms: 1820,
          error_code: null,
          error_message: null,
          retriable: false,
          synced_at: "2026-06-18T10:30:00Z",
          payload: {
            su_plugin_version: "wangjia-su/1.4.2",
            design_id: "design-yunqi-001",
            design_name: "云栖样板间 A 户型",
            model_key: "yunqi-su-model",
            source_version: "2026.06.18",
            file_size_kb: 8420,
            component_count: 12,
            face_count: 28,
            part_count: 3,
            checksum: "sha256:9a2c1f",
            extras: {},
          },
        },
      ],
    });
    const store = useQuantityStore();

    await store.loadSyncRecords({ status: "success" });

    expect(syncRecordRepository.listSyncRecords).toHaveBeenCalledWith({ status: "success" });
    expect(store.syncRecordsTotal).toBe(2);
    expect(store.syncRecords[0].project_code).toBe("XM-20260618-001");
    expect(store.syncRecordsLoading).toBe(false);
  });

  it("loads a single sync record through the repository", async () => {
    vi.mocked(syncRecordRepository.getSyncRecord).mockResolvedValue({
      id: "sync-009",
      project_code: "XM-20260625-001",
      sheet_id: null,
      status: "failed",
      model_source_version: "2026.06.25",
      component_count: 8,
      face_count: 19,
      part_count: 2,
      duration_ms: 410,
      error_code: "INGEST_PAYLOAD_TOO_LARGE",
      error_message: "推送数据超过单次最大体积限制，请在 SU 插件中拆分模型后重试。",
      retriable: false,
      synced_at: "2026-06-25T15:50:00Z",
      payload: {
        su_plugin_version: "wangjia-su/1.4.3",
        design_id: "design-cuihu-003",
        design_name: "翠湖天地精装",
        model_key: "cuihu-su-model",
        source_version: "2026.06.25",
        file_size_kb: 26540,
        component_count: 8,
        face_count: 19,
        part_count: 2,
        checksum: "sha256:ff2091",
        extras: {},
      },
    });
    const store = useQuantityStore();

    await store.loadSyncRecord("sync-009");

    expect(syncRecordRepository.getSyncRecord).toHaveBeenCalledWith("sync-009");
    expect(store.currentSyncRecord?.id).toBe("sync-009");
    expect(store.currentSyncRecord?.status).toBe("failed");
    expect(store.syncRecordLoading).toBe(false);
  });
});
