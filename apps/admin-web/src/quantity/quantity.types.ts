import type { components } from "../../../../packages/api-client/src/generated/schema";

export type QuantitySheetListItem = components["schemas"]["QuantitySheetListItem"];
export type QuantitySheetListResponse = components["schemas"]["QuantitySheetListResponse"];
export type QuantitySheetDetail = components["schemas"]["QuantitySheetDetailResponse"];
export type QuantityOperationVersion = components["schemas"]["QuantityOperationVersionResponse"];
export type QuantityPart = components["schemas"]["QuantityPartResponse"];
export type QuantityFace = components["schemas"]["QuantityFaceResponse"];
export type QuantityComparison = components["schemas"]["QuantityComparisonResponse"];
export type QuantityExport = components["schemas"]["QuantityExportResponse"];
export type OperationVersionInput = components["schemas"]["OperationVersionCreate"];
export type PartUpdateInput = components["schemas"]["PartOperationUpdate"];
export type ExportInput = components["schemas"]["QuantityExportCreate"];

export interface OperationVersionProgress {
  operation_version_id: string;
  part_count: number;
  matched_part_count: number;
  unmatched_part_count: number;
  match_rate: number;
}

export interface QuantityListFilters {
  keyword?: string;
  status?: string;
}

// 同步记录响应由后端 OpenAPI 契约生成，避免同步页面继续依赖本地 mock 数据结构。
export type QuantitySyncPayload = components["schemas"]["QuantitySyncPayloadResponse"];
export type QuantitySyncModelComponent = components["schemas"]["QuantitySyncModelComponentResponse"];
export type QuantitySyncModelFace = components["schemas"]["QuantitySyncModelFaceResponse"];
export type QuantitySyncModelPart = components["schemas"]["QuantitySyncModelPartResponse"];

// 一条同步记录对应一次 SU 插件推送：成功推送落库为算量单，失败推送记录异常原因。
export interface QuantitySyncRecord {
  id: string;
  project_code: string;
  sheet_id: string | null;
  status: "success" | "failed";
  model_source_version: string;
  model_version_no?: string | null;
  update_content?: string | null;
  designer_account?: string | null;
  component_count: number;
  face_count: number;
  part_count: number;
  duration_ms?: number | null;
  error_code: string | null;
  error_message: string | null;
  retriable: boolean;
  synced_at: string;
  payload: QuantitySyncPayload;
  raw_payload?: Record<string, unknown> | null;
}

export interface QuantitySyncRecordFilters {
  keyword?: string;
  status?: string;
}

export interface QuantitySyncRecordListResponse {
  total: number;
  items: QuantitySyncRecord[];
}

export interface QuantitySyncRecordRepository {
  listSyncRecords(filters?: QuantitySyncRecordFilters): Promise<QuantitySyncRecordListResponse>;
  getSyncRecord(recordId: string): Promise<QuantitySyncRecord>;
}

export interface QuantityRepository {
  listSheets(filters?: QuantityListFilters): Promise<QuantitySheetListResponse>;
  getSheet(sheetId: string, operationVersionId?: string): Promise<QuantitySheetDetail>;
  createOperationVersion(
    sheetId: string,
    input: OperationVersionInput,
  ): Promise<QuantityOperationVersion>;
  publishOperationVersion(
    sheetId: string,
    operationVersionId: string,
  ): Promise<QuantityOperationVersion>;
  listOperationVersionProgress(sheetId: string): Promise<OperationVersionProgress[]>;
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
  listSyncRecords(filters?: QuantitySyncRecordFilters): Promise<QuantitySyncRecordListResponse>;
  getSyncRecord(recordId: string): Promise<QuantitySyncRecord>;
}
