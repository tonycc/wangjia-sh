import { defineStore } from "pinia";
import { ref } from "vue";
import { quantityRepository } from "../quantity/quantityRepository";
import type {
  QuantityComparison,
  QuantityExport,
  QuantityListFilters,
  QuantityOperationVersion,
  QuantityPart,
  QuantitySkuCandidate,
  QuantitySheetDetail,
  QuantitySheetListItem,
  OperationVersionInput,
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
  const listLoading = ref(false);
  const detailLoading = ref(false);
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
      error.value = reason instanceof Error ? reason.message : "加载算量单失败";
    } finally {
      listLoading.value = false;
    }
  }

  async function loadDetail(sheetId: string, canReadPrices: boolean, operationVersionId?: string) {
    detailLoading.value = true;
    error.value = "";
    try {
      const response = await quantityRepository.getSheet(sheetId, operationVersionId);
      currentSheet.value = canReadPrices ? response : stripPriceFields(response);
    } catch (reason) {
      currentSheet.value = null;
      error.value = reason instanceof Error ? reason.message : "加载算量详情失败";
    } finally {
      detailLoading.value = false;
    }
  }

  async function createOperationVersion(
    sheetId: string,
    input: OperationVersionInput,
    canReadPrices: boolean,
  ): Promise<QuantityOperationVersion> {
    const version = await quantityRepository.createOperationVersion(sheetId, input);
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
    exports.value = await quantityRepository.listExports(sheetId);
  }

  async function requestExport(sheetId: string, input: ExportInput) {
    const record = await quantityRepository.createExport(sheetId, input);
    exports.value = [record, ...exports.value];
    return record;
  }

  async function searchSkus(keyword = ""): Promise<QuantitySkuCandidate[]> {
    return quantityRepository.searchSkus(keyword);
  }

  return {
    sheets,
    total,
    filters,
    currentSheet,
    comparison,
    exports,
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
    searchSkus,
  };
});
