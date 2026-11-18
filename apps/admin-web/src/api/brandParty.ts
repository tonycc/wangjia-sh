import { apiRequest } from "./client";

export interface BrandPartyAccount {
  id: string;
  display_name: string | null;
  account: string;
  status: string;
  is_admin: boolean;
  last_login_at: string | null;
}

export type SupplierStockStatus = "in_stock" | "not_in_stock";
export type SupplierCategory = "product" | "design";

export const supplierCategoryLabel: Record<SupplierCategory, string> = {
  product: "产品供应商",
  design: "设计供应商",
};

export interface BrandParty {
  id: string;
  name: string;
  region: string | null;
  contact_name: string | null;
  contact_phone: string | null;
  description: string | null;
  supplier_category: SupplierCategory;
  stock_status: SupplierStockStatus;
  is_annual_standard: boolean;
  status: string;
  primary_account: string | null;
  created_at: string;
}

export interface SupplierModelUsage {
  product_id: string;
  code: string;
  name: string;
  brand_name: string;
  project_count: number;
  quantity: number;
  share_percent: number;
}

export interface SupplierBrandUsage {
  brand_id: string;
  name: string;
  product_count: number;
  project_count: number;
  share_percent: number;
}

export interface SupplierAnalysis {
  product_count: number;
  active_product_count: number;
  project_count: number;
  used_model_count: number;
  basis: "quantity" | "project";
  models: SupplierModelUsage[];
  brands: SupplierBrandUsage[];
}

export interface BrandPartyDetail extends BrandParty {
  accounts: BrandPartyAccount[];
}

export interface BrandPartyCreated extends BrandPartyDetail {
  initial_password: string;
}

export interface BrandPartyAccountCreated extends BrandPartyAccount {
  initial_password: string;
}

export interface OwnSupplierAccount extends BrandPartyAccount {
  is_self: boolean;
}

export interface OwnSupplier {
  id: string;
  name: string;
  supplier_category: SupplierCategory;
  accounts: OwnSupplierAccount[];
}

export interface BrandPartyWriteInput {
  name: string;
  region?: string | null;
  contact_name: string;
  contact_phone: string;
  description?: string | null;
  supplier_category?: SupplierCategory;
  stock_status?: SupplierStockStatus;
  is_annual_standard?: boolean;
  account_name: string;
  account: string;
  password?: string | null;
}

export interface BrandPartyAccountInput {
  display_name: string;
  account: string;
  password?: string | null;
}

export function listBrandParties(
  query: { keyword?: string; status?: string; supplier_category?: string } = {},
) {
  return apiRequest<BrandParty[]>({
    method: "GET",
    path: "/api/v1/supply/brand-parties",
    query: {
      keyword: query.keyword || undefined,
      status: query.status || undefined,
      supplier_category: query.supplier_category || undefined,
    },
  });
}

export function getSupplierAnalysis(partyId: string) {
  return apiRequest<SupplierAnalysis>({
    method: "GET",
    path: `/api/v1/supply/brand-parties/${partyId}/analysis`,
  });
}

export function getBrandParty(partyId: string) {
  return apiRequest<BrandPartyDetail>({
    method: "GET",
    path: `/api/v1/supply/brand-parties/${partyId}`,
  });
}

export function createBrandParty(body: BrandPartyWriteInput) {
  return apiRequest<BrandPartyCreated>({
    method: "POST",
    path: "/api/v1/supply/brand-parties",
    body,
  });
}

export function updateBrandParty(
  partyId: string,
  body: Partial<Pick<
    BrandPartyWriteInput,
    | "name"
    | "region"
    | "contact_name"
    | "contact_phone"
    | "description"
    | "supplier_category"
    | "stock_status"
    | "is_annual_standard"
  >>,
) {
  return apiRequest<BrandPartyDetail>({
    method: "PATCH",
    path: `/api/v1/supply/brand-parties/${partyId}`,
    body,
  });
}

export function setBrandPartyStatus(partyId: string, status: "active" | "disabled") {
  return apiRequest<BrandPartyDetail>({
    method: "POST",
    path: `/api/v1/supply/brand-parties/${partyId}/${status === "active" ? "enable" : "disable"}`,
  });
}

export function addBrandPartyAccount(partyId: string, body: BrandPartyAccountInput) {
  return apiRequest<BrandPartyAccountCreated>({
    method: "POST",
    path: `/api/v1/supply/brand-parties/${partyId}/accounts`,
    body,
  });
}

export function setBrandPartyAccountStatus(
  partyId: string,
  accountId: string,
  status: "active" | "disabled",
) {
  return apiRequest<BrandPartyAccount>({
    method: "POST",
    path: `/api/v1/supply/brand-parties/${partyId}/accounts/${accountId}/${status === "active" ? "enable" : "disable"}`,
  });
}

export function getOwnSupplier() {
  return apiRequest<OwnSupplier>({
    method: "GET",
    path: "/api/v1/supply/my-brand-party",
  });
}

export function addOwnSupplierAccount(body: BrandPartyAccountInput) {
  return apiRequest<BrandPartyAccountCreated>({
    method: "POST",
    path: "/api/v1/supply/my-brand-party/accounts",
    body,
  });
}

export function setOwnSupplierAccountStatus(accountId: string, status: "active" | "disabled") {
  return apiRequest<BrandPartyAccount>({
    method: "POST",
    path: `/api/v1/supply/my-brand-party/accounts/${accountId}/${status === "active" ? "enable" : "disable"}`,
  });
}

export function resetOwnSupplierPassword(accountId: string) {
  return apiRequest<{ initial_password: string }>({
    method: "POST",
    path: `/api/v1/supply/my-brand-party/accounts/${accountId}/reset-password`,
  });
}

export function resetBrandPartyPassword(partyId: string, accountId: string) {
  return apiRequest<{ initial_password: string }>({
    method: "POST",
    path: `/api/v1/supply/brand-parties/${partyId}/accounts/${accountId}/reset-password`,
  });
}
