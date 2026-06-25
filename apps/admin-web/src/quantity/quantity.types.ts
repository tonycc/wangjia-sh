import type { components } from "../../../../packages/api-client/src/generated/schema";

export type QuantitySheetListItem = components["schemas"]["QuantitySheetListItem"];
export type QuantitySheetListResponse = components["schemas"]["QuantitySheetListResponse"];
export type QuantitySheetDetail = components["schemas"]["QuantitySheetDetailResponse"];
export type QuantityOperationVersion = components["schemas"]["QuantityOperationVersionResponse"];
export type QuantityPart = components["schemas"]["QuantityPartResponse"];
export type QuantityFace = components["schemas"]["QuantityFaceResponse"];
export type QuantityComparison = components["schemas"]["QuantityComparisonResponse"];
export type QuantityExport = components["schemas"]["QuantityExportResponse"];
export type QuantitySyncFailure = components["schemas"]["QuantitySyncFailureResponse"];
export type OperationVersionInput = components["schemas"]["OperationVersionCreate"];
export type PartUpdateInput = components["schemas"]["PartOperationUpdate"];
export type ExportInput = components["schemas"]["QuantityExportCreate"];

export interface QuantityListFilters {
  keyword?: string;
  status?: string;
}

export interface QuantitySkuCandidate {
  id: string;
  code: string;
  name: string;
  brandName: string;
  spec: string;
  unit: string;
  unitPrice: string;
  priceListName: string;
}

export interface QuantityRepository {
  listSheets(filters?: QuantityListFilters): Promise<QuantitySheetListResponse>;
  getSheet(sheetId: string, operationVersionId?: string): Promise<QuantitySheetDetail>;
  createOperationVersion(
    sheetId: string,
    input: OperationVersionInput,
  ): Promise<QuantityOperationVersion>;
  updatePart(
    sheetId: string,
    operationVersionId: string,
    partId: string,
    input: PartUpdateInput,
  ): Promise<QuantityPart>;
  compareOperations(
    sheetId: string,
    leftOperationVersionId: string,
    rightOperationVersionId: string,
  ): Promise<QuantityComparison>;
  listExports(sheetId: string): Promise<QuantityExport[]>;
  createExport(sheetId: string, input: ExportInput): Promise<QuantityExport>;
  listSyncFailures(sheetId: string): Promise<QuantitySyncFailure[]>;
  retryFailure(sheetId: string, failureId: string): Promise<Record<string, string>>;
  searchSkus(keyword?: string): Promise<QuantitySkuCandidate[]>;
}
