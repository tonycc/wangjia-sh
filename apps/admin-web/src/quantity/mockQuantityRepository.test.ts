import { describe, expect, it } from "vitest";
import { createMockQuantityRepository } from "./mockQuantityRepository";

describe("mock quantity repository", () => {
  it("provides filterable sample sheets for local acceptance", async () => {
    const repository = createMockQuantityRepository();

    expect((await repository.listSheets()).items).toHaveLength(2);
    expect((await repository.listSheets({ keyword: "云栖" })).items[0].project_code)
      .toBe("XM-20260618-001");
    expect((await repository.listSheets({ status: "sync_failed" })).items[0].name)
      .toBe("望江府全屋改造");
  });

  it("keeps SKU mapping, exports and retry state in the current mock session", async () => {
    const repository = createMockQuantityRepository();

    await repository.updatePart("quantity-sheet-001", "operation-v2", "part-paint", {
      sku_id: "sku-paint-white",
    });
    const updated = await repository.getSheet("quantity-sheet-001");
    expect(updated.parts.find((part) => part.id === "part-paint")?.mapped_sku_name)
      .toBe("净味墙面漆·暖白");

    const exportRecord = await repository.createExport("quantity-sheet-001", {
      operation_version_id: "operation-v2",
      format: "excel",
      template: "detailed",
      include_prices: true,
    });
    expect((await repository.listExports("quantity-sheet-001")).map((item) => item.id))
      .toContain(exportRecord.id);

    await repository.retryFailure("quantity-sheet-002", "sync-failure-001");
    expect((await repository.listSyncFailures("quantity-sheet-002"))[0].retriable).toBe(false);
  });

  it("returns detail for the requested operation version", async () => {
    const repository = createMockQuantityRepository();

    await repository.updatePart("quantity-sheet-001", "operation-v2", "part-paint", {
      sku_id: "sku-paint-white",
    });

    const latest = await repository.getSheet("quantity-sheet-001", "operation-v2");
    const published = await repository.getSheet("quantity-sheet-001", "operation-v1");

    expect(latest.parts.find((part) => part.id === "part-paint")?.mapped_sku_name)
      .toBe("净味墙面漆·暖白");
    expect(published.parts.find((part) => part.id === "part-paint")?.mapped_sku_name)
      .toBeUndefined();
  });
});
