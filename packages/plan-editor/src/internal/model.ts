import type { components } from "@tonycc/api-client";

export type Document = components["schemas"]["PlanDocument"];
export type Point = components["schemas"]["PlanPoint"];
export type Wall = components["schemas"]["PlanWall"];
export type Opening = components["schemas"]["PlanOpening"];
export type Furniture = components["schemas"]["PlanFurniture"];
export type Room = components["schemas"]["PlanRoom"];

export interface PlanLayoutSeed {
  schemaVersion: 1;
  catalogVersion: string;
  generatorVersion: string;
  furniture: Record<string, Furniture>;
}

export const CATALOG_VERSION = "1";
export const GENERATOR_VERSION = "1";

export const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

export function emptyDocument(planId: string, snapshotId: string, name: string): Document {
  return {
    schemaVersion: 1,
    catalogVersion: CATALOG_VERSION,
    generatorVersion: GENERATOR_VERSION,
    name,
    source: { kujialePlanId: planId, structureSnapshotId: snapshotId },
    nodes: {},
    walls: {},
    openings: {},
    structuralElements: {},
    rooms: {},
    furniture: {},
    measurements: {},
  };
}

export function readOnly(document: Document): boolean {
  return document.schemaVersion !== 1
    || document.catalogVersion !== CATALOG_VERSION
    || document.generatorVersion !== GENERATOR_VERSION;
}
