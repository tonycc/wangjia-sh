import { describe, expect, it, vi } from "vitest";
import { createMockQuantityRepository } from "./mockQuantityRepository";

vi.mock("../material/materialRepository", () => ({
  materialRepository: {
    getSku: vi.fn(async (skuId: string) => ({
      id: skuId,
      code: skuId,
      name: skuId === "c-288t" ? "288T-净水器" : skuId,
      category_id: "water-purifier",
      brand_id: "brand-central",
      brand_name: "集采价格表",
      description: null,
      status: "active",
      tags: [],
      price: "2999.00",
    })),
    listBrands: vi.fn(async () => ({
      brands: [{
        id: "brand-central",
        code: "central",
        name: "集采价格表",
        country: "中国",
        description: null,
        status: "active",
      }],
    })),
  },
}));

describe("mock quantity repository", () => {
  it("provides filterable sample sheets for local acceptance", async () => {
    const repository = createMockQuantityRepository();

    expect((await repository.listSheets()).items).toHaveLength(6);
    expect((await repository.listSheets({ keyword: "云栖" })).items[0].project_code)
      .toBe("XM-20260618-001");
    // 失败的推送不会落成算量单，因此已落库单都是 active，没有 sync_failed 单
    expect((await repository.listSheets({ status: "active" })).items).toHaveLength(6);
    expect((await repository.listSheets({ status: "sync_failed" })).items).toHaveLength(0);
  });

  it("keeps SKU mapping and exports in the current mock session", async () => {
    const repository = createMockQuantityRepository();

    await repository.updatePart("quantity-sheet-001", "operation-v2", "part-paint", {
      sku_id: "c-288t",
    });
    const updated = await repository.getSheet("quantity-sheet-001");
    expect(updated.parts.find((part) => part.id === "part-paint")?.mapped_sku_name)
      .toBe("288T-净水器");

    const exportRecord = await repository.createExport("quantity-sheet-001", {
      operation_version_id: "operation-v2",
      format: "excel",
      template: "detailed",
      include_prices: true,
    });
    expect((await repository.listExports("quantity-sheet-001")).map((item) => item.id))
      .toContain(exportRecord.id);
  });

  it("returns detail for the requested operation version", async () => {
    const repository = createMockQuantityRepository();

    // 不同运营版本基于不同模型复测，初始算量即存在差异，便于详情页切换版本呈现联动变化
    const v2Initial = await repository.getSheet("quantity-sheet-001", "operation-v2");
    const v1Initial = await repository.getSheet("quantity-sheet-001", "operation-v1");
    expect(v2Initial.parts.find((part) => part.id === "part-tile")?.quantity).toBe("30.00");
    expect(v1Initial.parts.find((part) => part.id === "part-tile")?.quantity).toBe("32.50");
    expect(v2Initial.total_amount).not.toBe(v1Initial.total_amount);

    await repository.updatePart("quantity-sheet-001", "operation-v2", "part-paint", {
      sku_id: "c-288t",
    });

    const latest = await repository.getSheet("quantity-sheet-001", "operation-v2");
    const published = await repository.getSheet("quantity-sheet-001", "operation-v1");

    expect(latest.parts.find((part) => part.id === "part-paint")?.mapped_sku_name)
      .toBe("288T-净水器");
    expect(published.parts.find((part) => part.id === "part-paint")?.mapped_sku_name)
      .toBeUndefined();
  });

  it("reports per operation version matching progress", async () => {
    const repository = createMockQuantityRepository();
    const progress = await repository.listOperationVersionProgress("quantity-sheet-001");
    const v2 = progress.find((item) => item.operation_version_id === "operation-v2");
    const v1 = progress.find((item) => item.operation_version_id === "operation-v1");
    // sheet-001 has 3 parts; operation-v2 继承 sample 的 2 个已匹配部品
    expect(v2?.part_count).toBe(3);
    expect(v2?.matched_part_count).toBe(2);
    expect(v2?.match_rate).toBe(67);
    // operation-v1 同样继承 sample 快照
    expect(v1?.matched_part_count).toBe(2);

    await repository.updatePart("quantity-sheet-001", "operation-v2", "part-paint", {
      sku_id: "c-288t",
    });
    const refreshed = await repository.listOperationVersionProgress("quantity-sheet-001");
    expect(refreshed.find((item) => item.operation_version_id === "operation-v2")?.matched_part_count)
      .toBe(3);
    expect(refreshed.find((item) => item.operation_version_id === "operation-v2")?.match_rate)
      .toBe(100);
    // v1 不受影响
    expect(refreshed.find((item) => item.operation_version_id === "operation-v1")?.matched_part_count)
      .toBe(2);
  });

  it("keeps project product matching when an operation SKU is cleared", async () => {
    const repository = createMockQuantityRepository();
    await repository.updatePart("quantity-sheet-001", "operation-v2", "part-table", { sku_id: null });

    const detail = await repository.getSheet("quantity-sheet-001", "operation-v2");
    const part = detail.parts.find((item) => item.id === "part-table");
    expect(part?.project_product_id).toBe("project-product-table");
    expect(part?.project_product_code).toBe("DT-03");
    expect(part?.product_name).toBe("橡木餐桌");
    expect(part?.mapped_sku_id).toBeNull();
    expect(part?.unit_price).toBeNull();
    const progress = await repository.listOperationVersionProgress("quantity-sheet-001");
    expect(progress.find((item) => item.operation_version_id === "operation-v2"))
      .toMatchObject({ matched_part_count: 2, unmatched_part_count: 1, match_rate: 67 });
    expect((await repository.listSheets()).items.find((item) => item.id === "quantity-sheet-001"))
      .toMatchObject({ matched_part_count: 2, unmatched_part_count: 1, match_rate: 67 });
  });

  it("publishes a draft operation version and rejects already published ones", async () => {
    const repository = createMockQuantityRepository();
    const published = await repository.publishOperationVersion("quantity-sheet-001", "operation-v2");
    expect(published.status).toBe("published");
    await expect(repository.publishOperationVersion("quantity-sheet-001", "operation-v2"))
      .rejects.toThrow("仅草稿版本可发布");
  });

  it("lists SU plugin sync records with status / keyword filters and newest first", async () => {
    const repository = createMockQuantityRepository();
    const all = await repository.listSyncRecords();
    expect(all.total).toBe(9);
    // 最近推送排在最前
    expect(all.items[0].synced_at).toBe("2026-06-25T16:12:00Z");

    const failed = await repository.listSyncRecords({ status: "failed" });
    expect(failed.total).toBe(3);
    expect(failed.items.every((record) => record.status === "failed")).toBe(true);
    expect(failed.items.some((record) => record.retriable)).toBe(true);

    const success = await repository.listSyncRecords({ status: "success" });
    expect(success.total).toBe(6);

    // keyword 同时匹配 project_code 与 design_name
    const yunqi = await repository.listSyncRecords({ keyword: "云栖" });
    expect(yunqi.total).toBe(2);
    expect(yunqi.items.every((record) => record.project_code === "XM-20260618-001")).toBe(true);

    const byCode = await repository.listSyncRecords({ keyword: "XM-20260621" });
    expect(byCode.total).toBe(2);
  });

  it("returns a single sync record by id and throws when missing", async () => {
    const repository = createMockQuantityRepository();
    const record = await repository.getSyncRecord("sync-001");
    expect(record.id).toBe("sync-001");
    expect(record.project_code).toBe("XM-20260618-001");
    expect(record.payload.su_plugin_version).toBe("wangjia-su/1.4.2");

    // 失败记录同样可读取，携带异常原因
    const failed = await repository.getSyncRecord("sync-009");
    expect(failed.status).toBe("failed");
    expect(failed.error_code).toBe("INGEST_PAYLOAD_TOO_LARGE");

    await expect(repository.getSyncRecord("sync-does-not-exist"))
      .rejects.toThrow("同步记录不存在");
  });
});
