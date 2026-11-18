import {
  createProject,
  getProject,
  listProjects,
  previewProjectCode,
  updateProject,
} from "../api/projects";
import type {
  CreateProjectInput,
  Project,
  ProjectRepository,
  UpdateProjectInput,
} from "./project.types";

function normalizeProject(response: Awaited<ReturnType<typeof getProject>>): Project {
  return {
    id: response.id,
    code: response.code,
    name: response.name,
    clientName: response.client_name ?? "",
    address: response.address ?? "",
    designerName: response.designer_name ?? "",
    phone: response.phone ?? "",
    remark: response.remark ?? "",
    headquarters: response.headquarters ?? false,
    organizationId: response.organization_id ?? null,
    organizationName: response.organization_name ?? null,
    designSupplierId: response.design_supplier_id ?? null,
    designSupplierName: response.design_supplier_name ?? null,
    createdAt: response.created_at,
    updatedAt: response.updated_at,
  };
}

export const apiProjectRepository: ProjectRepository = {
  async list(search = "") {
    const response = await listProjects(search || undefined);
    return response.map(normalizeProject);
  },

  async getById(id) {
    try {
      return normalizeProject(await getProject(id));
    } catch (error) {
      if (error instanceof Error && error.message.includes("项目不存在")) return null;
      throw error;
    }
  },

  async previewNextCode() {
    return (await previewProjectCode()).code;
  },

  async create(input: CreateProjectInput) {
    return normalizeProject(
      await createProject({
        code: input.code,
        name: input.name,
        client_name: input.clientName,
        address: input.address,
        designer_name: input.designerName,
        phone: input.phone,
        remark: input.remark,
        headquarters: input.headquarters ?? false,
        organization_id: input.organizationId ?? null,
        design_supplier_id: input.designSupplierId ?? null,
      }),
    );
  },

  async update(id: string, input: UpdateProjectInput) {
    return normalizeProject(
      await updateProject(id, {
        name: input.name,
        client_name: input.clientName,
        address: input.address,
        designer_name: input.designerName,
        phone: input.phone,
        remark: input.remark,
        ...(input.headquarters !== undefined || input.organizationId !== undefined
          ? {
            headquarters: input.headquarters ?? false,
            organization_id: input.organizationId ?? null,
          }
          : {}),
        ...(input.designSupplierId !== undefined
          ? { design_supplier_id: input.designSupplierId }
          : {}),
      }),
    );
  },
};
