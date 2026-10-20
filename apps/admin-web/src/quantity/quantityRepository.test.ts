import { beforeEach, describe, expect, it, vi } from "vitest";
import { quantityRepository } from "./quantityRepository";
const request = vi.hoisted(() => vi.fn());
vi.mock("../api/client", () => ({ apiRequest: request }));
beforeEach(() => { request.mockReset(); });

describe("真实算量数据仓库", () => {
  it("从 API 读取列表并保留搜索与状态筛选", async () => {
    request.mockResolvedValue({ total: 3, items: [
      { id: "real-1", project_code: "P1", name: "客厅", status: "active" },
      { id: "real-2", project_code: "P2", name: "卧室", status: "active" },
      { id: "real-3", project_code: "P1", name: "历史", status: "archived" },
    ] });
    expect(await quantityRepository.listSheets({ keyword: "p1", status: "active" })).toMatchObject({
      total: 1, items: [{ id: "real-1" }],
    });
    expect(request).toHaveBeenCalledWith(expect.objectContaining({ method: "GET", path: "/api/v1/supply/quantities" }));
  });
  it("API 失败时抛出错误，不回退到样例数据", async () => {
    request.mockRejectedValue(new Error("服务不可用"));
    await expect(quantityRepository.listSheets()).rejects.toThrow("服务不可用");
  });
  it("使用各运营版本的真实快照计算匹配进度", async () => {
    request.mockResolvedValueOnce({ operation_versions: [{ id: "v1" }, { id: "v2" }] })
      .mockResolvedValueOnce({ parts: [
        { project_product_id: "project-only", mapped_sku_id: null },
        { project_product_id: "project-and-sku", mapped_sku_id: "sku-1" },
        { mapped_sku_id: "sku-legacy" },
        { project_product_id: null, mapped_sku_id: null },
      ] })
      .mockResolvedValueOnce({ parts: [] });
    expect(await quantityRepository.listOperationVersionProgress("sheet")).toEqual([
      { operation_version_id: "v1", part_count: 4, matched_part_count: 3, unmatched_part_count: 1, match_rate: 75 },
      { operation_version_id: "v2", part_count: 0, matched_part_count: 0, unmatched_part_count: 0, match_rate: 0 },
    ]);
    expect(request).toHaveBeenCalledWith(expect.objectContaining({ query: { operation_version_id: "v1" } }));
  });
  it("详情、写入、发布、比较及导出全部走真实 API", async () => {
    request.mockResolvedValue({ id: "server-id" });
    await quantityRepository.getSheet("s/1", "v1");
    expect(request).toHaveBeenLastCalledWith(expect.objectContaining({ path: "/api/v1/supply/quantities/s%2F1", query: { operation_version_id: "v1" } }));
    await quantityRepository.createOperationVersion("s", { model_version_id: "m" });
    expect(request).toHaveBeenLastCalledWith(expect.objectContaining({ method: "POST", body: { model_version_id: "m" }, path: "/api/v1/supply/quantities/s/operation-versions" }));
    await quantityRepository.publishOperationVersion("s", "v/1");
    expect(request).toHaveBeenLastCalledWith({ method: "POST", path: "/api/v1/supply/quantities/s/operation-versions/v%2F1/publish" });
    await quantityRepository.updatePart("s", "v", "p", { notes: "复核" });
    expect(request).toHaveBeenLastCalledWith(expect.objectContaining({ method: "PATCH", body: { notes: "复核" } }));
    await quantityRepository.compareOperations("s", "a", "b");
    expect(request).toHaveBeenLastCalledWith(expect.objectContaining({ query: { left_operation_version_id: "a", right_operation_version_id: "b" } }));
    await quantityRepository.listExports("s");
    expect(request).toHaveBeenLastCalledWith({ method: "GET", path: "/api/v1/supply/quantities/s/exports" });
    const input = { operation_version_id: "v", format: "xlsx", template: "parts", include_prices: false };
    await quantityRepository.createExport("s", input);
    expect(request).toHaveBeenLastCalledWith({ method: "POST", path: "/api/v1/supply/quantities/s/exports", body: input });
  });
});
