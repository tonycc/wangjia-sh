import type { components } from "@tonycc/api-client";
import { composePlanLayout, withoutFurniture, type SeedDisposition } from "./compose";
import { box, contains } from "./internal/geometry";
import { importStructure } from "./internal/import";
import { catalog } from "./internal/layout";
import { clone, type Furniture, type Point } from "./internal/model";
import { regions } from "./internal/projection";

type PlanDocument = components["schemas"]["PlanDocument"];
type PlanLayoutSeed = components["schemas"]["PlanLayoutSeed"];
type StructureSnapshot = components["schemas"]["StructureSnapshot"];

export interface LayoutDraft {
  readonly document: PlanDocument;
  readonly importIssues: readonly string[];
  readonly version: number | null;
  readonly seedDisposition: SeedDisposition;
  readonly structureSnapshotId: string;
  furnitureAt(point: Point): string | null;
  roomAt(point: Point): string | null;
  categories(): { id: string; label: string }[];
  move(id: string, x: number, y: number): void;
  rotate(id: string, degrees: number): void;
  remove(id: string): void;
  seed(): PlanLayoutSeed;
  commitPreview(): { seed: PlanLayoutSeed; preview: PlanDocument };
  acknowledge(version: number | null, preview: PlanDocument): void;
}

export function createLayoutDraft(input: {
  snapshot: StructureSnapshot;
  planId: string;
  name: string;
  saved: PlanLayoutSeed | null;
  version: number | null;
  structureSnapshotId: string;
}): LayoutDraft {
  const imported = importStructure(input.snapshot, input.planId, input.name);
  const base = withoutFurniture(imported.document);
  const composed = composePlanLayout(base, input.saved);
  return new Draft(
    base,
    composed.document,
    composed.seedDisposition,
    input.saved,
    input.version,
    imported.issues.map((issue) => issue.message),
    input.structureSnapshotId,
  );
}

class Draft implements LayoutDraft {
  readonly importIssues: readonly string[];
  readonly structureSnapshotId: string;
  private preview: PlanDocument;
  private regionCache: { document: PlanDocument; rooms: ReturnType<typeof regions> } | null = null;
  private readonly base: ReturnType<typeof withoutFurniture>;
  private readonly occupied = new Set<string>();
  private versionValue: number | null;
  private disposition: SeedDisposition;

  constructor(
    base: ReturnType<typeof withoutFurniture>,
    preview: PlanDocument,
    disposition: SeedDisposition,
    saved: PlanLayoutSeed | null,
    version: number | null,
    importIssues: readonly string[],
    structureSnapshotId: string,
  ) {
    this.base = base;
    this.preview = preview;
    this.disposition = disposition;
    this.versionValue = version;
    this.importIssues = importIssues;
    this.structureSnapshotId = structureSnapshotId;
    this.claimSaved(saved, disposition);
  }

  get document(): PlanDocument {
    return this.preview;
  }

  get version(): number | null {
    return this.versionValue;
  }

  get seedDisposition(): SeedDisposition {
    return this.disposition;
  }

  furnitureAt(point: Point): string | null {
    let best: { id: string; area: number } | null = null;
    for (const [id, item] of Object.entries(this.preview.furniture)) {
      if (!contains(box(item.x, item.y, item.width, item.depth, item.rotation), point)) continue;
      const area = item.width * item.depth;
      if (!best || area < best.area) best = { id, area };
    }
    return best?.id ?? null;
  }

  roomAt(point: Point): string | null {
    return this.rooms().find((room) => contains(room.polygon, point))?.id ?? null;
  }

  categories(): { id: string; label: string }[] {
    return Object.entries(catalog.categories).map(([id, category]) => ({ id, label: category.label }));
  }

  move(id: string, x: number, y: number): void {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    this.edit(id, (item) => {
      item.x = x;
      item.y = y;
    });
  }

  rotate(id: string, degrees: number): void {
    if (!Number.isFinite(degrees)) return;
    this.edit(id, (item) => {
      item.rotation = ((item.rotation + degrees) % 360 + 360) % 360;
    });
  }

  remove(id: string): void {
    const item = this.preview.furniture[id];
    if (!item) return;
    const roomId = this.roomAt(item);
    if (roomId) this.occupied.add(roomId);
    delete this.preview.furniture[id];
    this.releaseIfEmpty(roomId);
  }

  seed(): PlanLayoutSeed {
    const furniture: PlanLayoutSeed["furniture"] = {};
    for (const roomId of this.occupied) {
      for (const [id, item] of this.furnitureIn(roomId)) furniture[id] = clone(item);
    }
    return {
      schemaVersion: 1,
      catalogVersion: this.base.catalogVersion,
      generatorVersion: this.base.generatorVersion,
      furniture,
    };
  }

  commitPreview(): { seed: PlanLayoutSeed; preview: PlanDocument } {
    const seed = this.seed();
    const preview = composePlanLayout(this.base, Object.keys(seed.furniture).length > 0 ? seed : null).document;
    return { seed, preview };
  }

  acknowledge(version: number | null, preview: PlanDocument): void {
    this.versionValue = version;
    this.preview = clone(preview);
    this.disposition = this.occupied.size > 0 ? "applied" : "absent";
  }

  private claimSaved(saved: PlanLayoutSeed | null, disposition: SeedDisposition): void {
    if (!saved || disposition !== "applied") return;
    for (const [id, item] of Object.entries(this.preview.furniture)) {
      if (!saved.furniture[id]) continue;
      const roomId = this.roomAt(item);
      if (roomId) this.occupied.add(roomId);
    }
  }

  private edit(id: string, apply: (item: Furniture) => void): void {
    const item = this.preview.furniture[id];
    if (!item) return;
    const before = this.roomAt(item);
    if (before) this.occupied.add(before);
    apply(item);
    item.origin = "user";
    const after = this.roomAt(item);
    if (after && after !== before) this.occupied.add(after);
    this.releaseIfEmpty(before);
  }

  private releaseIfEmpty(roomId: string | null): void {
    if (!roomId || this.furnitureIn(roomId).length > 0) return;
    this.occupied.delete(roomId);
    const seed = this.seed();
    const composed = composePlanLayout(this.base, Object.keys(seed.furniture).length > 0 ? seed : null);
    this.preview = composed.document;
    this.disposition = composed.seedDisposition;
  }

  private furnitureIn(roomId: string): [string, Furniture][] {
    return Object.entries(this.preview.furniture).filter(([, item]) => this.roomAt(item) === roomId);
  }

  private rooms(): ReturnType<typeof regions> {
    if (this.regionCache?.document !== this.preview) {
      this.regionCache = { document: this.preview, rooms: regions(this.preview) };
    }
    return this.regionCache.rooms;
  }
}
