import type { components } from "../../../../packages/api-client/src/generated/schema";
import { apiPostDownload, apiRequest } from "./client";

export type QuantitySheetListItem = components["schemas"]["QuantitySheetListItem"];
export type QuantitySheetListResponse = components["schemas"]["QuantitySheetListResponse"];
export type QuantitySheetDetail = components["schemas"]["QuantitySheetDetailResponse"];
export type QuantityOperationVersion = components["schemas"]["QuantityOperationVersionResponse"];
export type QuantityPart = components["schemas"]["QuantityPartResponse"];
export type QuantityFace = components["schemas"]["QuantityFaceResponse"];
export type QuantityComparison = components["schemas"]["QuantityComparisonResponse"];
export type QuantityExport = components["schemas"]["QuantityExportResponse"];
export type QuantitySyncRecord = components["schemas"]["QuantitySyncRecordResponse"];
export type QuantitySyncRecordListResponse = components["schemas"]["QuantitySyncRecordListResponse"];

export interface QuantityListFilters {
  keyword?: string;
  status?: string;
}

export function listQuantitySheets(
  filters: QuantityListFilters = {},
): Promise<QuantitySheetListResponse> {
  return apiRequest<QuantitySheetListResponse>({
    method: "GET",
    path: "/api/v1/supply/quantities",
    query: {
      keyword: filters.keyword,
      status: filters.status,
    },
  });
}

export function getQuantitySheet(
  sheetId: string,
  operationVersionId?: string,
): Promise<QuantitySheetDetail> {
  return apiRequest<QuantitySheetDetail>({
    method: "GET",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}`,
    query: {
      operation_version_id: operationVersionId,
    },
  });
}

export function createQuantityOperationVersion(
  sheetId: string,
  body: components["schemas"]["OperationVersionCreate"],
): Promise<QuantityOperationVersion> {
  return apiRequest<QuantityOperationVersion>({
    body,
    method: "POST",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/operation-versions`,
  });
}

export function publishQuantityOperationVersion(
  sheetId: string,
  operationVersionId: string,
): Promise<QuantityOperationVersion> {
  return apiRequest<QuantityOperationVersion>({
    method: "POST",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/operation-versions/${encodeURIComponent(operationVersionId)}/publish`,
  });
}

export function updateQuantityPart(
  sheetId: string,
  operationVersionId: string,
  partId: string,
  body: components["schemas"]["PartOperationUpdate"],
): Promise<QuantityPart> {
  return apiRequest<QuantityPart>({
    body,
    method: "PATCH",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/operation-versions/${encodeURIComponent(operationVersionId)}/parts/${encodeURIComponent(partId)}`,
  });
}

export function compareQuantityOperations(
  sheetId: string,
  leftOperationVersionId: string,
  rightOperationVersionId: string,
): Promise<QuantityComparison> {
  return apiRequest<QuantityComparison>({
    method: "GET",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/compare`,
    query: {
      left_operation_version_id: leftOperationVersionId,
      right_operation_version_id: rightOperationVersionId,
    },
  });
}

export function listQuantityExports(sheetId: string): Promise<QuantityExport[]> {
  return apiRequest<QuantityExport[]>({
    method: "GET",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/exports`,
  });
}

export function createQuantityExport(
  sheetId: string,
  body: components["schemas"]["QuantityExportCreate"],
): Promise<QuantityExport> {
  return apiRequest<QuantityExport>({
    body,
    method: "POST",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/exports`,
  });
}

export function listQuantitySyncRecords(
  filters: { keyword?: string; status?: string } = {},
): Promise<QuantitySyncRecordListResponse> {
  return apiRequest<QuantitySyncRecordListResponse>({
    method: "GET",
    path: "/api/v1/supply/quantities/sync-records",
    query: {
      keyword: filters.keyword,
      status: filters.status,
    },
  });
}

export function getQuantitySyncRecord(recordId: string): Promise<QuantitySyncRecord> {
  return apiRequest<QuantitySyncRecord>({
    method: "GET",
    path: `/api/v1/supply/quantities/sync-records/${encodeURIComponent(recordId)}`,
  });
}

export function downloadQuantityExport(
  sheetId: string,
  body: {
    operation_version_id: string;
    format: string;
    template: string;
    include_prices: boolean;
  },
): Promise<{ blob: Blob; filename: string | null }> {
  return apiPostDownload(
    `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/exports/download`,
    body,
  );
}
