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
  const active = tree.nodes.filter((node) => node.kind !== "headquarters" && node.status === "active");
  const activeIds = new Set(active.map((node) => node.id));
  const roots = active.filter((node) => !node.parent_id || !activeIds.has(node.parent_id));
  const append = (node: OrganizationNode, prefix: string, seen: Set<string>) => {
    if (seen.has(node.id)) return;
    seen.add(node.id);
    const label = prefix ? `${prefix} / ${node.name}` : node.name;
    options.push({ value: node.id, label });
    for (const child of active) {
      if (child.parent_id === node.id) append(child, label, seen);
    }
  };
  const seen = new Set<string>();
  for (const root of roots) append(root, "", seen);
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
