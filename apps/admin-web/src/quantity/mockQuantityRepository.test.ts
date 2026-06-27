import { describe, expect, it } from "vitest";
import { createMockQuantityRepository } from "./mockQuantityRepository";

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

  it("publishes a draft operation version and rejects already published ones", async () => {
    const repository = createMockQuantityRepository();
    const published = await repository.publishOperationVersion("quantity-sheet-001", "operation-v2");
    expect(published.status).toBe("published");
    await expect(repository.publishOperationVersion("quantity-sheet-001", "operation-v2"))
      .rejects.toThrow("仅草稿版本可发布");
  });
});
