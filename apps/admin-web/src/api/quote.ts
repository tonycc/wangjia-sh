import { apiRequest } from "./client";

// ---------------------------------------------------------------------------
// Quote List
// ---------------------------------------------------------------------------
export interface QuoteListParams {
  keyword?: string;
  status?: string;
  page?: number;
  page_size?: number;
}

export function listQuotes(params: QuoteListParams = {}) {
  const query: Record<string, string | undefined> = {
    keyword: params.keyword || undefined,
    status: params.status || undefined,
    page: params.page?.toString() || undefined,
    page_size: params.page_size?.toString() || undefined,
  };
  return apiRequest<{
    total: number;
    page: number;
    page_size: number;
    items: import("../../../../packages/api-client/src/generated/schema").components["schemas"]["QuoteProjectListItem"][];
  }>({
    method: "GET",
    path: "/api/v1/supply/quotes",
    query,
  });
}

// ---------------------------------------------------------------------------
// Quote Detail
// ---------------------------------------------------------------------------
export function getQuoteDetail(quoteId: string) {
  return apiRequest<import("../../../../packages/api-client/src/generated/schema").components["schemas"]["QuoteDetailResponse"]>({
    method: "GET",
    path: `/api/v1/supply/quotes/${encodeURIComponent(quoteId)}`,
  });
}

// ---------------------------------------------------------------------------
// BoM Item Update
// ---------------------------------------------------------------------------
export interface BomItemUpdateData {
  quantity?: string;
  notes?: string | null;
}

export function updateBomItem(
  quoteId: string,
  itemId: string,
  data: BomItemUpdateData,
) {
  return apiRequest<import("../../../../packages/api-client/src/generated/schema").components["schemas"]["BomItemResponse"]>({
    method: "PATCH",
    path: `/api/v1/supply/quotes/${encodeURIComponent(quoteId)}/bom/${encodeURIComponent(itemId)}`,
    body: data,
  });
}

// ---------------------------------------------------------------------------
// Archive Quote
// ---------------------------------------------------------------------------
export function archiveQuote(quoteId: string) {
  return apiRequest<import("../../../../packages/api-client/src/generated/schema").components["schemas"]["QuoteProjectListItem"]>({
    method: "POST",
    path: `/api/v1/supply/quotes/${encodeURIComponent(quoteId)}/archive`,
  });
}

// ---------------------------------------------------------------------------
// Delete Quote
// ---------------------------------------------------------------------------
export function deleteQuote(quoteId: string) {
  return apiRequest<Record<string, unknown>>({
    method: "DELETE",
    path: `/api/v1/supply/quotes/${encodeURIComponent(quoteId)}`,
  });
}
