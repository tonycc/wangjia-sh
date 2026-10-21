import type { components } from "@tonycc/api-client";
import { placeSeed } from "./internal/compose-layout";
import { defaultLayout } from "./internal/layout";
import { clone, type Document, type Furniture } from "./internal/model";

export { placeSeed, composePlanLayout } from "./internal/compose-layout";

type PlanDocument = components["schemas"]["PlanDocument"];
type PlanLayoutSeed = components["schemas"]["PlanLayoutSeed"];

declare const unfurnished: unique symbol;

export type UnfurnishedPlan = PlanDocument & { readonly [unfurnished]: true };

export type SeedDisposition = "applied" | "absent" | "stale" | "unplaced";

type LayoutResult = ReturnType<typeof defaultLayout>;

export interface ComposeResult extends LayoutResult {
  readonly seedDisposition: SeedDisposition;
}

export function withoutFurniture(document: PlanDocument): UnfurnishedPlan {
  const next = clone(document);
  next.furniture = {};
  return next as UnfurnishedPlan;
}

function numeric(item: Furniture): boolean {
  return [item.x, item.y, item.rotation, item.width, item.depth, item.height].every(
    (value) => typeof value === "number" && Number.isFinite(value),
  );
}

/** 运营端打开布局：空家具底稿 + 种子处置结果（applied/absent/stale/unplaced）。 */
export function composeWithSeedDisposition(
  document: UnfurnishedPlan,
  seed: PlanLayoutSeed | null,
): ComposeResult {
  if (Object.keys(document.furniture).length > 0) {
    throw new Error("composeWithSeedDisposition requires a plan with no furniture");
  }
  const finish = (disposition: SeedDisposition, input: Document = document): ComposeResult => ({
    ...defaultLayout(input),
    seedDisposition: disposition,
  });
  if (!seed || Object.keys(seed.furniture).length === 0) return finish("absent");
  if (seed.catalogVersion !== document.catalogVersion || seed.generatorVersion !== document.generatorVersion) {
    return finish("stale");
  }
  const furniture: Record<string, Furniture> = {};
  for (const [id, item] of Object.entries(seed.furniture)) {
    if (numeric(item)) furniture[id] = item;
  }
  const seeded = placeSeed(document, {
    schemaVersion: 1,
    catalogVersion: seed.catalogVersion,
    generatorVersion: seed.generatorVersion,
    furniture,
  });
  const placed = Object.keys(furniture).filter((id) => seeded.furniture[id]).length;
  return finish(placed > 0 ? "applied" : "unplaced", seeded);
}
