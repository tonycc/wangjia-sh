import {
  getQuantitySyncRecord,
  listQuantitySyncRecords,
} from "../api/quantity";
import type {
  QuantitySyncRecord,
  QuantitySyncRecordFilters,
  QuantitySyncRecordListResponse,
  QuantitySyncRecordRepository,
} from "./quantity.types";

function normalizeSyncRecord(
  response: Awaited<ReturnType<typeof getQuantitySyncRecord>>,
): QuantitySyncRecord {
  return {
    id: response.id,
    project_code: response.project_code,
    sheet_id: response.sheet_id ?? null,
    status: response.status === "failed" ? "failed" : "success",
    model_source_version: response.model_source_version,
    model_version_no: response.model_version_no ?? null,
    update_content: response.update_content ?? null,
    designer_account: response.designer_account ?? null,
    component_count: response.component_count,
    face_count: response.face_count,
    part_count: response.part_count,
    duration_ms: response.duration_ms ?? null,
    error_code: response.error_code ?? null,
    error_message: response.error_message ?? null,
    retriable: response.retriable,
    synced_at: response.synced_at,
    raw_payload: response.raw_payload ?? null,
    payload: {
      su_plugin_version: response.payload.su_plugin_version ?? "",
      design_id: response.payload.design_id ?? "",
      design_name: response.payload.design_name,
      model_key: response.payload.model_key ?? "",
      source_version: response.payload.source_version ?? "",
      file_size_kb: response.payload.file_size_kb ?? null,
      component_count: response.payload.component_count,
      face_count: response.payload.face_count,
      part_count: response.payload.part_count,
      checksum: response.payload.checksum ?? "",
      extras: response.payload.extras ?? {},
      model: response.payload.model ?? [],
    },
  };
}

export const syncRecordRepository: QuantitySyncRecordRepository = {
  async listSyncRecords(
    filters: QuantitySyncRecordFilters = {},
  ): Promise<QuantitySyncRecordListResponse> {
    const response = await listQuantitySyncRecords(filters);
    return {
      total: response.total,
      items: response.items.map(normalizeSyncRecord),
    };
  },

  async getSyncRecord(recordId: string): Promise<QuantitySyncRecord> {
    return normalizeSyncRecord(await getQuantitySyncRecord(recordId));
  },
};
