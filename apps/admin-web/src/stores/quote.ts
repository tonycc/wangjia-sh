import { defineStore } from "pinia";
import { ref } from "vue";
import { getErrorMessage } from "../api/client";
import {
  listQuotes,
  getQuoteDetail,
  updateBomItem,
  archiveQuote,
  deleteQuote,
  mapBomToSku as apiMapBomToSku,
  createExport,
  getExportStatus,
  type BomItemUpdateData,
  type ExportStatusResponse,
} from "../api/quote";

export interface QuoteProjectListItem {
  id: string;
  code: string;
  name: string;
  client_name: string;
  status: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface QuoteImportInfo {
  id: string;
  status: string;
  protocol_version: string;
  plugin_version: string;
  su_version: string;
  created_at?: string | null;
}

export interface BomItemResponse {
  id: string;
  scene_id: string;
  surface_type: string;
  material_tag: string;
  quantity: string;
  unit: string;
  mapped_sku_id?: string | null;
  sku_code_snapshot?: string | null;
  sku_name_snapshot?: string | null;
  brand_name_snapshot?: string | null;
  unit_price_snapshot?: string | null;
  subtotal?: string | null;
  notes?: string | null;
}

export interface QuoteSceneResponse {
  id: string;
  code: string;
  name: string;
  area_m2: string;
  sort_order: number;
  bom_items?: BomItemResponse[];
}

export interface QuoteDetailResponse {
  id: string;
  code: string;
  name: string;
  client_name: string;
  address: string;
  status: string;
  active_import?: QuoteImportInfo | null;
  scenes?: QuoteSceneResponse[];
  total_amount?: string | null;
  unmapped_count: number;
  bom_count: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export const useQuoteStore = defineStore("quote", () => {
  // List
  const quotes = ref<QuoteProjectListItem[]>([]);
  const total = ref(0);
  const listLoading = ref(false);

  // Detail
  const currentQuote = ref<QuoteDetailResponse | null>(null);
  const detailLoading = ref(false);

  // Filters
  const keyword = ref("");
  const statusFilter = ref("");
  const page = ref(1);
  const pageSize = ref(20);

  // Bom draft (for unsaved edits)
  const bomDraft = ref<Record<string, BomItemUpdateData>>({});

  const error = ref("");

  // ---- List ----
  async function fetchList() {
    listLoading.value = true;
    error.value = "";
    try {
      const resp = await listQuotes({
        keyword: keyword.value || undefined,
        status: statusFilter.value || undefined,
        page: page.value,
        page_size: pageSize.value,
      });
      quotes.value = resp.items;
      total.value = resp.total;
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      listLoading.value = false;
    }
  }

  // ---- Detail ----
  async function fetchDetail(quoteId: string) {
    detailLoading.value = true;
    error.value = "";
    try {
      currentQuote.value = await getQuoteDetail(quoteId);
    } catch (err) {
      error.value = getErrorMessage(err);
    } finally {
      detailLoading.value = false;
    }
  }

  // ---- BoM Edit ----
  async function saveBomEdit(quoteId: string, itemId: string) {
    const draft = bomDraft.value[itemId];
    if (!draft) return;
    try {
      const updated = await updateBomItem(quoteId, itemId, draft);
      // Update the bom item in the current quote
      if (currentQuote.value?.scenes) {
        for (const scene of currentQuote.value.scenes) {
          if (scene.bom_items) {
            const idx = scene.bom_items.findIndex((b) => b.id === itemId);
            if (idx >= 0) {
              scene.bom_items[idx] = updated;
            }
          }
        }
      }
      // Clear draft
      delete bomDraft.value[itemId];
    } catch (err) {
      error.value = getErrorMessage(err);
      throw err;
    }
  }

  // ---- Archive ----
  async function archive(quoteId: string) {
    error.value = "";
    try {
      await archiveQuote(quoteId);
      // Update local list item status
      const item = quotes.value.find((q) => q.id === quoteId);
      if (item) {
        item.status = "archived";
      }
      if (currentQuote.value && currentQuote.value.id === quoteId) {
        currentQuote.value.status = "archived";
      }
    } catch (err) {
      error.value = getErrorMessage(err);
      throw err;
    }
  }

  // ---- Delete ----
  async function remove(quoteId: string) {
    error.value = "";
    try {
      await deleteQuote(quoteId);
      quotes.value = quotes.value.filter((q) => q.id !== quoteId);
      total.value = Math.max(0, total.value - 1);
    } catch (err) {
      error.value = getErrorMessage(err);
      throw err;
    }
  }

  // ---- Reset filters ----
  function resetFilters() {
    keyword.value = "";
    statusFilter.value = "";
    page.value = 1;
  }

  function initBomDraft(item: BomItemResponse) {
    if (!bomDraft.value[item.id]) {
      bomDraft.value[item.id] = {
        quantity: item.quantity,
        notes: item.notes,
      };
    }
  }

  // ---- SKU Mapping ----
  const mappingLoading = ref(false);

  async function mapBomToSku(quoteId: string, itemId: string, skuId: string) {
    mappingLoading.value = true;
    error.value = "";
    try {
      const updated = await apiMapBomToSku(quoteId, itemId, skuId);
      // Update the bom item in the current quote
      if (currentQuote.value?.scenes) {
        for (const scene of currentQuote.value.scenes) {
          if (scene.bom_items) {
            const idx = scene.bom_items.findIndex((b) => b.id === itemId);
            if (idx >= 0) {
              scene.bom_items[idx] = updated;
            }
          }
        }
      }
      return updated;
    } catch (err) {
      error.value = getErrorMessage(err);
      throw err;
    } finally {
      mappingLoading.value = false;
    }
  }

  // ---- Export ----
  const exportJobs = ref<ExportStatusResponse[]>([]);
  const exportLoading = ref(false);

  async function requestExport(quoteId: string, format: string, template: string) {
    exportLoading.value = true;
    error.value = "";
    try {
      const job = await createExport(quoteId, {
        format: format as "excel" | "pdf",
        template: template as "detailed" | "summary" | "simple",
      });
      exportJobs.value.unshift(job);
      return job;
    } catch (err) {
      error.value = getErrorMessage(err);
      throw err;
    } finally {
      exportLoading.value = false;
    }
  }

  async function pollExportStatus(quoteId: string, exportId: string) {
    const job = await getExportStatus(quoteId, exportId);
    // Replace the job in the list
    const idx = exportJobs.value.findIndex((j) => j.id === exportId);
    if (idx >= 0) {
      exportJobs.value[idx] = job;
    }
    return job;
  }

  return {
    quotes,
    total,
    listLoading,
    currentQuote,
    detailLoading,
    keyword,
    statusFilter,
    page,
    pageSize,
    bomDraft,
    error,
    fetchList,
    fetchDetail,
    saveBomEdit,
    archive,
    remove,
    resetFilters,
    initBomDraft,
    mappingLoading,
    mapBomToSku,
    exportJobs,
    exportLoading,
    requestExport,
    pollExportStatus,
  };
});
