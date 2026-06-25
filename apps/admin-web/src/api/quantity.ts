import type { components } from "../../../../packages/api-client/src/generated/schema";
import { apiRequest } from "./client";

export type QuantitySheetListItem = components["schemas"]["QuantitySheetListItem"];
export type QuantitySheetListResponse = components["schemas"]["QuantitySheetListResponse"];
export type QuantitySheetDetail = components["schemas"]["QuantitySheetDetailResponse"];
export type QuantityOperationVersion = components["schemas"]["QuantityOperationVersionResponse"];
export type QuantityPart = components["schemas"]["QuantityPartResponse"];
export type QuantityFace = components["schemas"]["QuantityFaceResponse"];
export type QuantityComparison = components["schemas"]["QuantityComparisonResponse"];
export type QuantityExport = components["schemas"]["QuantityExportResponse"];
export type QuantitySyncFailure = components["schemas"]["QuantitySyncFailureResponse"];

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

export function listQuantitySyncFailures(sheetId: string): Promise<QuantitySyncFailure[]> {
  return apiRequest<QuantitySyncFailure[]>({
    method: "GET",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/sync-failures`,
  });
}

export function retryQuantityFailure(
  sheetId: string,
  failureId: string,
): Promise<Record<string, string>> {
  return apiRequest<Record<string, string>>({
    method: "POST",
    path: `/api/v1/supply/quantities/${encodeURIComponent(sheetId)}/sync-failures/${encodeURIComponent(failureId)}/retry`,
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
