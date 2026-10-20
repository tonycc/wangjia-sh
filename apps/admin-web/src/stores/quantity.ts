import { defineStore } from "pinia";
import { ref } from "vue";
import { quantityRepository } from "../quantity/quantityRepository";
import { syncRecordRepository } from "../quantity/syncRecordRepository";
import type {
  QuantityComparison,
  QuantityExport,
  QuantityListFilters,
  QuantityOperationVersion,
  QuantityPart,
  QuantitySheetDetail,
  QuantitySheetListItem,
  QuantitySyncRecord,
  QuantitySyncRecordFilters,
  OperationVersionInput,
  OperationVersionProgress,
  PartUpdateInput,
  ExportInput,
} from "../quantity/quantity.types";

function stripPriceFields(detail: QuantitySheetDetail): QuantitySheetDetail {
  const sanitized = { ...detail };
  delete sanitized.total_amount;
  sanitized.parts = detail.parts.map((part) => {
    const safePart = { ...part };
    delete safePart.unit_price;
    delete safePart.subtotal;
    delete safePart.price_list_name;
    return safePart;
  });
  return sanitized;
}

export const useQuantityStore = defineStore("quantity", () => {
  const sheets = ref<QuantitySheetListItem[]>([]);
  const total = ref(0);
  const filters = ref<QuantityListFilters>({});
  const currentSheet = ref<QuantitySheetDetail | null>(null);
  const comparison = ref<QuantityComparison | null>(null);
  const exports = ref<QuantityExport[]>([]);
  const operationProgress = ref<Record<string, OperationVersionProgress>>({});
  const syncRecords = ref<QuantitySyncRecord[]>([]);
  const syncRecordsTotal = ref(0);
  const currentSyncRecord = ref<QuantitySyncRecord | null>(null);
  const listLoading = ref(false);
  const detailLoading = ref(false);
  const syncRecordsLoading = ref(false);
  const syncRecordLoading = ref(false);
  const error = ref("");

  async function loadSheets(nextFilters: QuantityListFilters = filters.value) {
    listLoading.value = true;
    error.value = "";
    filters.value = nextFilters;
    try {
      const response = await quantityRepository.listSheets(nextFilters);
      sheets.value = response.items;
      total.value = response.total;
    } catch (reason) {
      sheets.value = [];
      total.value = 0;
      error.value = reason instanceof Error ? reason.message : "加载算量单失败";
    } finally {
      listLoading.value = false;
    }
  }

  let detailRequest = 0;
  async function loadDetail(sheetId: string, canReadPrices: boolean, operationVersionId?: string) {
    const request = ++detailRequest;
    currentSheet.value = null;
    detailLoading.value = true;
    error.value = "";
    try {
      const response = await quantityRepository.getSheet(sheetId, operationVersionId);
      if (request !== detailRequest) return;
      currentSheet.value = canReadPrices ? response : stripPriceFields(response);
    } catch (reason) {
      if (request !== detailRequest) return;
      currentSheet.value = null;
      error.value = reason instanceof Error ? reason.message : "加载算量详情失败";
    } finally {
      if (request === detailRequest) detailLoading.value = false;
    }
  }

  async function createOperationVersion(
    sheetId: string,
    input: OperationVersionInput,
    canReadPrices: boolean,
  ): Promise<QuantityOperationVersion> {
    const version = await quantityRepository.createOperationVersion(sheetId, input);
    await loadDetail(sheetId, canReadPrices);
    await loadOperationProgress(sheetId);
    return version;
  }

  async function publishVersion(
    sheetId: string,
    operationVersionId: string,
    canReadPrices: boolean,
  ): Promise<QuantityOperationVersion> {
    const version = await quantityRepository.publishOperationVersion(sheetId, operationVersionId);
    await loadDetail(sheetId, canReadPrices);
    await loadOperationProgress(sheetId);
    return version;
  }

  async function loadOperationProgress(sheetId: string): Promise<void> {
    operationProgress.value = {};
    try {
      const list = await quantityRepository.listOperationVersionProgress(sheetId);
      operationProgress.value = Object.fromEntries(
        list.map((item) => [item.operation_version_id, item]),
      );
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : "加载版本匹配进度失败";
    }
  }

  async function savePart(
    sheetId: string,
    operationVersionId: string,
    partId: string,
    input: PartUpdateInput,
    canReadPrices: boolean,
  ): Promise<QuantityPart> {
    const part = await quantityRepository.updatePart(sheetId, operationVersionId, partId, input);
    await loadDetail(sheetId, canReadPrices, operationVersionId);
    return part;
  }

  async function loadComparison(
    sheetId: string,
    leftOperationVersionId: string,
    rightOperationVersionId: string,
  ) {
    comparison.value = await quantityRepository.compareOperations(
      sheetId,
      leftOperationVersionId,
      rightOperationVersionId,
    );
  }

  async function loadSupplementary(sheetId: string) {
    exports.value = [];
    try {
      exports.value = await quantityRepository.listExports(sheetId);
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : "加载导出记录失败";
    }
  }

  async function loadSyncRecords(filters: QuantitySyncRecordFilters = {}) {
    syncRecordsLoading.value = true;
    error.value = "";
    try {
      const response = await syncRecordRepository.listSyncRecords(filters);
      syncRecords.value = response.items;
      syncRecordsTotal.value = response.total;
    } catch (reason) {
      error.value = reason instanceof Error ? reason.message : "加载同步记录失败";
    } finally {
      syncRecordsLoading.value = false;
    }
  }

  async function loadSyncRecord(recordId: string) {
    syncRecordLoading.value = true;
    error.value = "";
    try {
      currentSyncRecord.value = await syncRecordRepository.getSyncRecord(recordId);
    } catch (reason) {
      currentSyncRecord.value = null;
      error.value = reason instanceof Error ? reason.message : "加载同步记录详情失败";
    } finally {
      syncRecordLoading.value = false;
    }
  }

  async function requestExport(sheetId: string, input: ExportInput) {
    const record = await quantityRepository.createExport(sheetId, input);
    exports.value = [record, ...exports.value];
    return record;
  }

  return {
    sheets,
    total,
    filters,
    currentSheet,
    comparison,
    exports,
    operationProgress,
    syncRecords,
    syncRecordsTotal,
    currentSyncRecord,
    listLoading,
    detailLoading,
    syncRecordsLoading,
    syncRecordLoading,
    error,
    loadSheets,
    loadDetail,
    createOperationVersion,
    publishVersion,
    loadOperationProgress,
    savePart,
    loadComparison,
    loadSupplementary,
    requestExport,
    loadSyncRecords,
    loadSyncRecord,
  };
});
