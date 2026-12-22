/**
 * 编辑内核的原型包装，表现按设计方案第 5 节：打开完整方案、空房间不自动补家具、所有修改可撤销和重做。
 * 正式实现会写进 plan-editor；这里借用运行时可访问的私有字段，只供原型使用。
 */
import { clone, createLayoutDraft, withoutFurniture, type LayoutDraft } from "@tonycc/plan-editor";
import type { components } from "@tonycc/api-client";
import type { StructureSnapshot } from "./plans";

export type PlanDocument = components["schemas"]["PlanDocument"];
type Base = ReturnType<typeof withoutFurniture>;

interface Internals {
  preview: PlanDocument;
  base: Base;
  structureDirty: boolean;
  regionCache: unknown;
  history: unknown[];
  centers: Map<string, unknown>;
  fillEmptyRooms: () => void;
}
interface Step {
  preview: string;
  base: string;
  structureDirty: boolean;
}

const MAX_STEPS = 50;

export interface PlanDraft {
  readonly kernel: LayoutDraft;
  readonly document: PlanDocument;
  /** 一次拖动从 begin 到 end 只记一步；没有变化时不记。 */
  begin(): void;
  end(): boolean;
  /** 放弃进行中的操作，回到 begin 时。 */
  cancel(): void;
  canUndo(): boolean;
  canRedo(): boolean;
  undo(): boolean;
  redo(): boolean;
}

/** 首次导入：按房间自动布置家具。 */
export function layoutPlan(snapshot: StructureSnapshot, planId: string, name: string): PlanDocument {
  const draft = createLayoutDraft({ snapshot, planId, name, saved: null, version: null, structureSnapshotId: snapshot.id });
  return clone(draft.document);
}

export function openDraft(snapshot: StructureSnapshot, document: PlanDocument): PlanDraft {
  const kernel = createLayoutDraft({
    snapshot,
    planId: document.source.kujialePlanId,
    name: document.name,
    saved: null,
    version: null,
    structureSnapshotId: snapshot.id,
  });
  const inner = kernel as unknown as Internals;
  const load = (preview: PlanDocument, base: Base, structureDirty: boolean) => {
    inner.preview = preview;
    inner.base = base;
    inner.structureDirty = structureDirty;
    inner.regionCache = null;
    inner.history = [];
    inner.centers.clear();
  };
  inner.fillEmptyRooms = () => {};
  load(clone(document), withoutFurniture(clone(document)), true);

  const take = (): Step => ({
    preview: JSON.stringify(inner.preview),
    base: JSON.stringify(inner.base),
    structureDirty: inner.structureDirty,
  });
  const apply = (step: Step) => load(JSON.parse(step.preview), JSON.parse(step.base), step.structureDirty);
  const undoSteps: Step[] = [];
  const redoSteps: Step[] = [];
  let pending: Step | null = null;

  return {
    kernel,
    get document() {
      return inner.preview;
    },
    begin() {
      pending ??= take();
    },
    end() {
      const before = pending;
      pending = null;
      if (!before || before.preview === JSON.stringify(inner.preview)) return false;
      undoSteps.push(before);
      if (undoSteps.length > MAX_STEPS) undoSteps.shift();
      redoSteps.length = 0;
      return true;
    },
    cancel() {
      if (pending) apply(pending);
      pending = null;
    },
    canUndo: () => undoSteps.length > 0,
    canRedo: () => redoSteps.length > 0,
    undo() {
      const step = undoSteps.pop();
      if (!step) return false;
      redoSteps.push(take());
      apply(step);
      return true;
    },
    redo() {
      const step = redoSteps.pop();
      if (!step) return false;
      undoSteps.push(take());
      apply(step);
      return true;
    },
  };
}
