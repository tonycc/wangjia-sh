import { defineStore } from "pinia";
import { ref } from "vue";
import { getErrorMessage } from "../api/client";
import {
  compareQuantityOperations,
  createQuantityExport,
  createQuantityOperationVersion,
  getQuantitySheet,
  listQuantityExports,
  listQuantitySheets,
  listQuantitySyncFailures,
  retryQuantityFailure,
  updateQuantityPart,
  type QuantityComparison,
  type QuantityExport,
  type QuantityListFilters,
  type QuantityOperationVersion,
  type QuantityPart,
  type QuantitySheetDetail,
  type QuantitySheetListItem,
  type QuantitySyncFailure,
} from "../api/quantity";
import type { components } from "../../../../packages/api-client/src/generated/schema";

type OperationVersionInput = components["schemas"]["OperationVersionCreate"];
type PartUpdateInput = components["schemas"]["PartOperationUpdate"];
type ExportInput = components["schemas"]["QuantityExportCreate"];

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
  const syncFailures = ref<QuantitySyncFailure[]>([]);
  const listLoading = ref(false);
  const detailLoading = ref(false);
  const error = ref("");

  async function loadSheets(nextFilters: QuantityListFilters = filters.value) {
    listLoading.value = true;
    error.value = "";
    filters.value = nextFilters;
    try {
      const response = await listQuantitySheets(nextFilters);
      sheets.value = response.items;
      total.value = response.total;
    } catch (reason) {
      error.value = getErrorMessage(reason, "加载算量单失败");
    } finally {
      listLoading.value = false;
    }
  }

  async function loadDetail(sheetId: string, canReadPrices: boolean) {
    detailLoading.value = true;
    error.value = "";
    try {
      const response = await getQuantitySheet(sheetId);
      currentSheet.value = canReadPrices ? response : stripPriceFields(response);
    } catch (reason) {
      currentSheet.value = null;
      error.value = getErrorMessage(reason, "加载算量详情失败");
    } finally {
      detailLoading.value = false;
    }
  }

  async function createOperationVersion(
    sheetId: string,
    input: OperationVersionInput,
    canReadPrices: boolean,
  ): Promise<QuantityOperationVersion> {
    const version = await createQuantityOperationVersion(sheetId, input);
    await loadDetail(sheetId, canReadPrices);
    return version;
  }

  async function savePart(
    sheetId: string,
    operationVersionId: string,
    partId: string,
    input: PartUpdateInput,
    canReadPrices: boolean,
  ): Promise<QuantityPart> {
    const part = await updateQuantityPart(sheetId, operationVersionId, partId, input);
    await loadDetail(sheetId, canReadPrices);
    return part;
  }

  async function loadComparison(
    sheetId: string,
    leftOperationVersionId: string,
    rightOperationVersionId: string,
  ) {
    comparison.value = await compareQuantityOperations(
      sheetId,
      leftOperationVersionId,
      rightOperationVersionId,
    );
  }

  async function loadSupplementary(sheetId: string) {
    const [exportRecords, failures] = await Promise.all([
      listQuantityExports(sheetId),
      listQuantitySyncFailures(sheetId),
    ]);
    exports.value = exportRecords;
    syncFailures.value = failures;
  }

  async function requestExport(sheetId: string, input: ExportInput) {
    const record = await createQuantityExport(sheetId, input);
    exports.value = [record, ...exports.value];
    return record;
  }

  async function retryFailure(sheetId: string, failureId: string) {
    const result = await retryQuantityFailure(sheetId, failureId);
    await loadSupplementary(sheetId);
    return result;
  }

  return {
    sheets,
    total,
    filters,
    currentSheet,
    comparison,
    exports,
    syncFailures,
    listLoading,
    detailLoading,
    error,
    loadSheets,
    loadDetail,
    createOperationVersion,
    savePart,
    loadComparison,
    loadSupplementary,
    requestExport,
    retryFailure,
  };
});
