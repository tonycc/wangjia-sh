import { apiRequest } from "./client";

export interface BrandPartyAccount {
  id: string;
  display_name: string | null;
  account: string;
  status: string;
  last_login_at: string | null;
}

export interface BrandParty {
  id: string;
  name: string;
  region: string | null;
  contact_name: string | null;
  contact_phone: string | null;
  description: string | null;
  status: string;
  primary_account: string | null;
  created_at: string;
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

export interface BrandPartyWriteInput {
  name: string;
  region?: string | null;
  contact_name: string;
  contact_phone: string;
  description?: string | null;
  account_name: string;
  account: string;
  password?: string | null;
}

export interface BrandPartyAccountInput {
  display_name: string;
  account: string;
  password?: string | null;
}

export function listBrandParties(query: { keyword?: string; status?: string } = {}) {
  return apiRequest<BrandParty[]>({
    method: "GET",
    path: "/api/v1/supply/brand-parties",
    query: {
      keyword: query.keyword || undefined,
      status: query.status || undefined,
    },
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
  body: Partial<Pick<BrandPartyWriteInput, "name" | "region" | "contact_name" | "contact_phone" | "description">>,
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

export function resetBrandPartyPassword(partyId: string, accountId: string) {
  return apiRequest<{ initial_password: string }>({
    method: "POST",
    path: `/api/v1/supply/brand-parties/${partyId}/accounts/${accountId}/reset-password`,
  });
}
