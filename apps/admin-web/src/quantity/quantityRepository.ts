import * as api from "../api/quantity";
import { syncRecordRepository } from "./syncRecordRepository";
import type { QuantityRepository } from "./quantity.types";

export const quantityRepository: QuantityRepository = {
  async listSheets(filters = {}) {
    const response = await api.listQuantitySheets();
    // 当前列表 API 返回租户下全部算量单，搜索与状态筛选在前端完成。
    const keyword = filters.keyword?.trim().toLocaleLowerCase() ?? "";
    const items = response.items.filter((sheet) =>
      (!filters.status || sheet.status === filters.status)
      && (!keyword || [sheet.name, sheet.project_code].some((value) => value.toLocaleLowerCase().includes(keyword))),
    );
    return { total: items.length, items };
  },
  getSheet: api.getQuantitySheet,
  createOperationVersion: api.createQuantityOperationVersion,
  publishOperationVersion: api.publishQuantityOperationVersion,
  async listOperationVersionProgress(sheetId) {
    const sheet = await api.getQuantitySheet(sheetId);
    return Promise.all(sheet.operation_versions.map(async (operation) => {
      const detail = await api.getQuantitySheet(sheetId, operation.id);
      const partCount = detail.parts.length;
      const matched = detail.parts.filter((part) => part.project_product_id || part.mapped_sku_id).length;
      return {
        operation_version_id: operation.id,
        part_count: partCount,
        matched_part_count: matched,
        unmatched_part_count: partCount - matched,
        match_rate: partCount ? Math.round(matched / partCount * 100) : 0,
      };
    }));
  },
  updatePart: api.updateQuantityPart,
  compareOperations: api.compareQuantityOperations,
  listExports: api.listQuantityExports,
  createExport: api.createQuantityExport,
  ...syncRecordRepository,
};
