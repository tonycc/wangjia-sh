import type { ImportBatchItem, ProductItem } from "../../api/material";

export const MANUAL_DRAFT_BATCH_ID = "__manual__";
export const MAX_SUBMIT_PRODUCTS = 1000;

export interface DraftBatchRow {
  id: string;
  batch_no: string;
  title: string;
  source_kind: "import" | "manual";
  source_party_name: string | null;
  created_by_name: string | null;
  created_at: string | null;
  products: ProductItem[];
  draft_count: number;
  uncategorized_count: number;
  expired_count: number;
}

function latestTimestamp(products: ProductItem[]): string | null {
  let latest: string | null = null;
  let latestMs = -Infinity;
  for (const product of products) {
    const value = product.created_at ?? product.updated_at ?? null;
    if (!value) continue;
    const ms = Date.parse(value);
    if (!Number.isNaN(ms) && ms > latestMs) {
      latestMs = ms;
      latest = value;
    } else if (latest === null) {
      latest = value;
    }
  }
  return latest;
}

function timestampOf(value?: string | null): number {
  if (!value) return 0;
  const ms = Date.parse(value);
  return Number.isNaN(ms) ? 0 : ms;
}

function countStats(products: ProductItem[]) {
  let uncategorized = 0;
  let expired = 0;
  for (const product of products) {
    if (!product.category_id) uncategorized += 1;
    if (product.is_expired) expired += 1;
  }
  return { uncategorized, expired };
}

/**
 * 将草稿产品与导入来源批次聚合为统一的草稿批次行：
 * - 有 import_batch_id 的草稿归入对应导入批次；
 * - 手工新建（无 import_batch_id）的草稿聚合为一条「手工新建草稿」组。
 */
export function buildDraftBatchRows(
  products: ProductItem[],
  importBatches: ImportBatchItem[],
): DraftBatchRow[] {
  const drafts = products.filter((product) => (product.approval_status ?? "approved") === "draft");
  const byImportBatchId = new Map<string, ProductItem[]>();
  const manualDrafts: ProductItem[] = [];

  for (const product of drafts) {
    if (product.import_batch_id) {
      const bucket = byImportBatchId.get(product.import_batch_id) ?? [];
      bucket.push(product);
      byImportBatchId.set(product.import_batch_id, bucket);
    } else {
      manualDrafts.push(product);
    }
  }

  const rows: DraftBatchRow[] = [];
  const seenBatchIds = new Set<string>();

  for (const batch of importBatches) {
    seenBatchIds.add(batch.id);
    const batchProducts = byImportBatchId.get(batch.id) ?? [];
    const draftCount = batchProducts.length > 0 ? batchProducts.length : batch.draft_count;
    if (draftCount <= 0) continue;
    const stats = countStats(batchProducts);
    rows.push({
      id: batch.id,
      batch_no: batch.batch_no,
      title: batch.source_filename || batch.batch_no,
      source_kind: "import",
      source_party_name: batch.source_party_name ?? null,
      created_by_name: batch.created_by_name ?? null,
      created_at: batch.created_at ?? latestTimestamp(batchProducts),
      products: batchProducts,
      draft_count: draftCount,
      uncategorized_count: stats.uncategorized,
      expired_count: stats.expired,
    });
  }

  // 兜底：存在带 import_batch_id 但尚未进入 importBatches 列表的草稿产品
  for (const [batchId, batchProducts] of byImportBatchId.entries()) {
    if (seenBatchIds.has(batchId) || batchProducts.length === 0) continue;
    const stats = countStats(batchProducts);
    rows.push({
      id: batchId,
      batch_no: "—",
      title: "模板导入草稿",
      source_kind: "import",
      source_party_name: null,
      created_by_name: null,
      created_at: latestTimestamp(batchProducts),
      products: batchProducts,
      draft_count: batchProducts.length,
      uncategorized_count: stats.uncategorized,
      expired_count: stats.expired,
    });
  }

  if (manualDrafts.length > 0) {
    const stats = countStats(manualDrafts);
    rows.push({
      id: MANUAL_DRAFT_BATCH_ID,
      batch_no: "—",
      title: "手工新建草稿",
      source_kind: "manual",
      source_party_name: null,
      created_by_name: null,
      created_at: latestTimestamp(manualDrafts),
      products: manualDrafts,
      draft_count: manualDrafts.length,
      uncategorized_count: stats.uncategorized,
      expired_count: stats.expired,
    });
  }

  return rows.sort((a, b) => timestampOf(b.created_at) - timestampOf(a.created_at));
}
