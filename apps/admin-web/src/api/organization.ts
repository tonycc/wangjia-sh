import { apiRequest } from "./client";

export interface TenantProfile {
  id: string;
  code: string;
  name: string;
  contact_name: string | null;
  phone: string | null;
  address: string | null;
  description: string | null;
}

export interface OrganizationNode {
  id: string;
  parent_id: string | null;
  kind: "headquarters" | "branch" | "project";
  name: string;
  status: "active" | "disabled";
  remark: string | null;
  direct_member_count: number;
}

export interface OrganizationTree {
  nodes: OrganizationNode[];
  can_select_headquarters: boolean;
}

export interface CompanyOption {
  value: string;
  label: string;
}

export function getTenantProfile(tenantId: string): Promise<TenantProfile> {
  return apiRequest<TenantProfile>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/profile`,
  });
}

export function updateTenantProfile(
  tenantId: string,
  body: {
    name: string;
    contact_name: string | null;
    phone: string | null;
    address: string | null;
    description: string | null;
  },
): Promise<TenantProfile> {
  return apiRequest<TenantProfile>({
    body,
    method: "PATCH",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/profile`,
  });
}

export function listOrganizations(tenantId: string): Promise<OrganizationTree> {
  return apiRequest<OrganizationTree>({
    method: "GET",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/organizations`,
  });
}

export function createOrganization(
  tenantId: string,
  body: { kind: "branch" | "project"; name: string; parent_id?: string | null; remark?: string | null },
): Promise<OrganizationNode> {
  return apiRequest<OrganizationNode>({
    body,
    method: "POST",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/organizations`,
  });
}

export function updateOrganization(
  tenantId: string,
  organizationId: string,
  body: { name?: string; remark?: string | null; status?: "active" | "disabled" },
): Promise<OrganizationNode> {
  return apiRequest<OrganizationNode>({
    body,
    method: "PATCH",
    path: `/api/v1/identity/tenants/${encodeURIComponent(tenantId)}/organizations/${encodeURIComponent(organizationId)}`,
  });
}

export function companyOptions(tree: OrganizationTree): CompanyOption[] {
  const options: CompanyOption[] = [];
  const headquarters = tree.nodes.find((node) => node.kind === "headquarters");
  if (tree.can_select_headquarters && headquarters) {
    options.push({ value: "headquarters", label: headquarters.name });
  }
  const branches = tree.nodes.filter((node) => node.kind === "branch" && node.status === "active");
  for (const branch of branches) {
    options.push({ value: branch.id, label: branch.name });
    for (const child of tree.nodes) {
      if (child.parent_id === branch.id && child.status === "active") {
        options.push({ value: child.id, label: `${branch.name} / ${child.name}` });
      }
    }
  }
  return options;
}

export function companyPayload(companyId: string): {
  headquarters: boolean;
  organization_id: string | null;
} {
  if (companyId === "headquarters") {
    return { headquarters: true, organization_id: null };
  }
  return { headquarters: false, organization_id: companyId || null };
}
