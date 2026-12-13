import type { components } from "../../../../packages/api-client/src/generated/schema";
import { createLayoutDraft, importStructure, normalize, type LayoutDraft } from "@tonycc/plan-editor";
import { apiRequest } from "../api/client";
import type { PlanSessionPayload } from "./handoff";

type FloorPlanSearchResponse = components["schemas"]["FloorPlanSearchResponse"];
type FloorPlanSearchResult = components["schemas"]["FloorPlanSearchResult"];
type FloorPlanAreaCatalog = components["schemas"]["FloorPlanAreaCatalog"];
type FloorPlanCommunitySearchResult = components["schemas"]["FloorPlanCommunitySearchResult"];
type CreateSnapshotResponse = components["schemas"]["CreateSnapshotResponse"];
type OpsPlanLayoutEnvelope = components["schemas"]["OpsPlanLayoutEnvelope"];
type WritePlanLayoutResult = components["schemas"]["WritePlanLayoutResult"];
type CreateSnapshotRequest = components["schemas"]["CreateSnapshotRequest"];
export type OpsPlanLayoutListItem = components["schemas"]["OpsPlanLayoutListItem"];
export type OpsPlanLayoutListResponse = components["schemas"]["OpsPlanLayoutListResponse"];
export type { FloorPlanCommunitySearchResult };

export interface FloorPlanSearchQuery {
  city?: string;
  keyword?: string;
  area_id?: number;
  community_id?: string;
  community?: string;
  spec_type?: number;
  area_type?: number;
  start?: number;
  num?: number;
}

export async function listSavedLayouts(query: {
  keyword?: string;
  start?: number;
  num?: number;
}): Promise<OpsPlanLayoutListResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/ops/plan-layouts",
    query: {
      keyword: query.keyword || undefined,
      start: query.start === undefined ? undefined : String(query.start),
      num: query.num === undefined ? undefined : String(query.num),
    },
  });
}

export async function listFloorPlanAreas(): Promise<FloorPlanAreaCatalog> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/ops/floorplans/areas",
  });
}

export async function searchCommunities(query: {
  area_id: number;
  keyword: string;
}): Promise<FloorPlanCommunitySearchResult[]> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/ops/floorplans/communities/search",
    query: {
      area_id: String(query.area_id),
      keyword: query.keyword,
    },
  });
}

export async function searchFloorPlans(query: FloorPlanSearchQuery): Promise<FloorPlanSearchResponse> {
  return apiRequest({
    method: "GET",
    path: "/api/v1/ops/floorplans/search",
    query: {
      city: query.city || undefined,
      keyword: query.keyword || undefined,
      community: query.community || undefined,
      community_id: query.community_id || undefined,
      area_id: query.area_id === undefined ? undefined : String(query.area_id),
      spec_type: query.spec_type === undefined ? undefined : String(query.spec_type),
      area_type: query.area_type === undefined ? undefined : String(query.area_type),
      start: query.start === undefined ? undefined : String(query.start),
      num: query.num === undefined ? undefined : String(query.num),
    },
  });
}

export function toSearchResult(item: OpsPlanLayoutListItem): FloorPlanSearchResult {
  return {
    plan_id: item.plan_id,
    city: item.city,
    community_name: item.community_name,
    name: item.name,
    area_square_meters: item.area_square_meters,
    room_summary: item.room_summary,
    thumbnail_url: item.thumbnail_url ?? undefined,
    source: "kujiale",
  };
}

export async function preparePlanSession(plan: FloorPlanSearchResult): Promise<PlanSessionPayload> {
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
  const imported = importStructure(created.structure_snapshot, plan.plan_id, plan.name);
  let document = imported.document;
  document.furniture = {};
  if (envelope.seed?.structure) {
    document.nodes = JSON.parse(JSON.stringify(envelope.seed.structure.nodes));
    document.walls = JSON.parse(JSON.stringify(envelope.seed.structure.walls));
    document.openings = JSON.parse(JSON.stringify(envelope.seed.structure.openings));
    document.rooms = JSON.parse(JSON.stringify(envelope.seed.structure.rooms));
    document = normalize(document, [], true);
  }
  const savedRooms = envelope.seed?.rooms ?? null;
  if (savedRooms) {
    for (const [id, override] of Object.entries(savedRooms)) {
      const room = document.rooms[id];
      if (!room) continue;
      document.rooms[id] = { ...room, name: override.name, type: override.type };
    }
  }
  const roomEdits: PlanSessionPayload["roomEdits"] = {};
  for (const [id, room] of Object.entries(document.rooms)) {
    roomEdits[id] = { name: room.name, type: room.type };
  }
  return {
    plan,
    structureSnapshotId: created.structure_snapshot.id,
    snapshot: created.structure_snapshot,
    seed: envelope.seed,
    version: envelope.version,
    document,
    importIssues: imported.issues.map((issue) => issue.message),
    roomEdits,
  };
}

export function createDraftFromSession(session: PlanSessionPayload): LayoutDraft {
  return createLayoutDraft({
    snapshot: session.snapshot,
    planId: session.plan.plan_id,
    name: session.plan.name,
    saved: session.seed,
    version: session.version,
    structureSnapshotId: session.structureSnapshotId,
    roomEdits: session.roomEdits,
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

export async function deleteSavedLayout(layoutId: string, expectedVersion: number): Promise<void> {
  await apiRequest({
    method: "DELETE",
    path: `/api/v1/ops/plan-layouts/layouts/${encodeURIComponent(layoutId)}`,
    query: { expected_version: String(expectedVersion) },
  });
}
