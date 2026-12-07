import type { components } from "../../../../packages/api-client/src/generated/schema";

type FloorPlanSearchResult = components["schemas"]["FloorPlanSearchResult"];
type StructureSnapshot = components["schemas"]["StructureSnapshot"];
type PlanLayoutSeed = components["schemas"]["PlanLayoutSeed"];
type PlanDocument = components["schemas"]["PlanDocument"];

export interface PlanRoomEdit {
  name: string;
  type: string;
}

export interface PlanSessionPayload {
  plan: FloorPlanSearchResult;
  structureSnapshotId: string;
  snapshot: StructureSnapshot;
  seed: PlanLayoutSeed | null;
  version: number | null;
  /** 导入后的空家具结构稿，供确认页展示与改空间。 */
  document: PlanDocument;
  importIssues: string[];
  roomEdits: Record<string, PlanRoomEdit>;
}

const PREFIX = "ops-plan-session:";

export function putPlanSession(payload: PlanSessionPayload): string {
  const key = `${PREFIX}${crypto.randomUUID()}`;
  sessionStorage.setItem(key, JSON.stringify(payload));
  return key;
}

export function readPlanSession(key: string | null | undefined): PlanSessionPayload | null {
  if (!key || !key.startsWith(PREFIX)) return null;
  const raw = sessionStorage.getItem(key);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as PlanSessionPayload;
  } catch {
    return null;
  }
}

export function writePlanSession(key: string, payload: PlanSessionPayload): void {
  sessionStorage.setItem(key, JSON.stringify(payload));
}

export function clearPlanSession(key: string | null | undefined): void {
  if (key) sessionStorage.removeItem(key);
}

export function resolvePlanWindowUrl(
  path: string,
  baseUrl: string = import.meta.env.BASE_URL || "/",
  origin: string = window.location.origin,
): string {
  if (/^https?:\/\//i.test(path)) return path;
  const trimmedBase = baseUrl.replace(/^\/+|\/+$/g, "");
  const normalizedBase = trimmedBase ? `/${trimmedBase}/` : "/";
  const fullPath =
    normalizedBase !== "/" && path.startsWith(normalizedBase)
      ? path
      : `${normalizedBase}${path.replace(/^\/+/, "")}`;
  return `${origin}${fullPath}`;
}

export function openPlanWindow(path: string): void {
  const url = resolvePlanWindowUrl(path);
  window.open(url, "_blank", "noopener,noreferrer");
}
