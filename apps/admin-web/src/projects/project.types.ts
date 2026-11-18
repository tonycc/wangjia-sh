export interface Project {
  id: string;
  code: string;
  name: string;
  clientName: string;
  address: string;
  designerName: string;
  phone: string;
  remark: string;
  headquarters: boolean;
  organizationId: string | null;
  organizationName: string | null;
  designSupplierId: string | null;
  designSupplierName: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface CreateProjectInput {
  code?: string;
  name: string;
  clientName?: string;
  address?: string;
  designerName?: string;
  phone?: string;
  remark?: string;
  headquarters?: boolean;
  organizationId?: string | null;
  designSupplierId?: string | null;
}

export interface UpdateProjectInput {
  name: string;
  clientName?: string;
  address?: string;
  designerName?: string;
  phone?: string;
  remark?: string;
  headquarters?: boolean;
  organizationId?: string | null;
  designSupplierId?: string | null;
}

export interface ProjectRepository {
  list(search?: string): Promise<Project[]>;
  getById(id: string): Promise<Project | null>;
  previewNextCode(): Promise<string>;
  create(input: CreateProjectInput): Promise<Project>;
  update(id: string, input: UpdateProjectInput): Promise<Project>;
}
