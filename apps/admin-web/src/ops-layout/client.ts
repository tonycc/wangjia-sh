import type { components } from "../../../../packages/api-client/src/generated/schema";
import { createLayoutDraft, type LayoutDraft } from "@tonycc/plan-editor";
import { apiRequest } from "../api/client";

type FloorPlanSearchResponse = components["schemas"]["FloorPlanSearchResponse"];
type FloorPlanSearchResult = components["schemas"]["FloorPlanSearchResult"];
type CreateSnapshotResponse = components["schemas"]["CreateSnapshotResponse"];
type OpsPlanLayoutEnvelope = components["schemas"]["OpsPlanLayoutEnvelope"];
type WritePlanLayoutResult = components["schemas"]["WritePlanLayoutResult"];
type CreateSnapshotRequest = components["schemas"]["CreateSnapshotRequest"];

export interface FloorPlanSearchQuery {
  city?: string;
  keyword?: string;
  start?: number;
  num?: number;
}

export async function searchFloorPlans(query: FloorPlanSearchQuery): Promise<FloorPlanSearchResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/ops/floorplans/search",
    query: {
      city: query.city || undefined,
      keyword: query.keyword || undefined,
      start: query.start === undefined ? undefined : String(query.start),
      num: query.num === undefined ? undefined : String(query.num),
    },
  });
}

export async function openLayout(plan: FloorPlanSearchResult): Promise<LayoutDraft> {
  const body: CreateSnapshotRequest = {
    city: plan.city,
    community_name: plan.community_name,
    name: plan.name,
    area_square_meters: plan.area_square_meters,
    room_summary: plan.room_summary,
    thumbnail_url: plan.thumbnail_url,
    community_id: plan.community_id,
    province: plan.province,
  };
  const created = await apiRequest<CreateSnapshotResponse>({
    method: "POST",
    path: `/api/v1/ops/floorplans/${encodeURIComponent(plan.plan_id)}/snapshots`,
    body,
  });
  const envelope = await apiRequest<OpsPlanLayoutEnvelope>({
    method: "GET",
    path: `/api/v1/ops/plan-layouts/${encodeURIComponent(created.structure_snapshot.id)}`,
  });
  return createLayoutDraft({
    snapshot: created.structure_snapshot,
    planId: plan.plan_id,
    name: plan.name,
    saved: envelope.seed,
    version: envelope.version,
    structureSnapshotId: created.structure_snapshot.id,
  });
}

export async function saveLayout(draft: LayoutDraft): Promise<void> {
  const committed = draft.commitPreview();
  const result = await apiRequest<WritePlanLayoutResult>({
    method: "PUT",
    path: `/api/v1/ops/plan-layouts/${encodeURIComponent(draft.structureSnapshotId)}`,
    body: {
      expected_version: draft.version,
      seed: committed.seed,
    },
  });
  draft.acknowledge(result.version, committed.preview);
}
