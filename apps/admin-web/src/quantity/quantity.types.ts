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

// SU 算量插件单次推送的原始请求摘要，用于在同步记录详情中回看原始数据。
export interface QuantitySyncPayload {
  su_plugin_version: string;
  design_id: string;
  design_name: string;
  model_key: string;
  source_version: string;
  file_size_kb: number;
  component_count: number;
  face_count: number;
  part_count: number;
  checksum: string;
  extras: Record<string, string>;
  // 推送过来的原始模型组件：未经匹配 / 价格加工，按组件 → 面 / 部品层级组织。
  // 失败推送若在解析前即被拒（如体积超限），可能不存在模型结构。
  model?: QuantitySyncModelComponent[];
}

// SU 插件推送的原始模型组件：每个组件包含其下的算量面与部品。
export interface QuantitySyncModelComponent {
  id: string;
  name: string;
  faces: QuantitySyncModelFace[];
  parts: QuantitySyncModelPart[];
}

export interface QuantitySyncModelFace {
  id: string;
  code: string;
  material_tag: string;
  area_m2: string;
}

export interface QuantitySyncModelPart {
  id: string;
  face_id?: string | null;
  code: string;
  name: string;
  quantity: string;
  unit: string;
  material_tag: string;
}

// 一条同步记录对应一次 SU 插件推送：成功推送落库为算量单，失败推送记录异常原因。
export interface QuantitySyncRecord {
  id: string;
  project_code: string;
  sheet_id: string | null;
  status: "success" | "failed";
  model_source_version: string;
  component_count: number;
  face_count: number;
  part_count: number;
  duration_ms: number;
  error_code: string | null;
  error_message: string | null;
  retriable: boolean;
  synced_at: string;
  payload: QuantitySyncPayload;
}

export interface QuantitySyncRecordFilters {
  keyword?: string;
  status?: string;
}

export interface QuantitySyncRecordListResponse {
  total: number;
  items: QuantitySyncRecord[];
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
