import type {
  CreateProjectInput,
  Project,
  ProjectRepository,
  UpdateProjectInput,
} from "./project.types";

interface MockProjectRepositoryOptions {
  initialProjects?: Project[];
  now?: () => Date;
}

const sampleProjects: Project[] = [
  {
    id: "project-001",
    code: "XM-20260618-001",
    name: "云栖样板间",
    clientName: "王女士",
    address: "杭州市西湖区云栖小镇",
    designerName: "林晓",
    phone: "13800000001",
    remark: "现代简约风格",
    headquarters: true,
    organizationId: null,
    organizationName: "望家装饰",
    designSupplierId: null,
    designSupplierName: null,
    createdAt: "2026-06-18 10:30",
    updatedAt: "2026-06-18 10:30",
  },
  {
    id: "project-002",
    code: "XM-20260620-001",
    name: "望江府全屋改造",
    clientName: "陈先生",
    address: "杭州市上城区望江府",
    designerName: "周然",
    phone: "13900000002",
    remark: "保留原木地板",
    headquarters: false,
    organizationId: null,
    organizationName: null,
    designSupplierId: null,
    designSupplierName: null,
    createdAt: "2026-06-20 14:20",
    updatedAt: "2026-06-20 14:20",
  },
];

function formatDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}${month}${day}`;
}

function formatDateTime(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${year}-${month}-${day} ${hours}:${minutes}`;
}

function normalizeInput(input: CreateProjectInput | UpdateProjectInput): Omit<Project, "id" | "code" | "createdAt" | "updatedAt"> {
  const name = input.name.trim();
  if (!name) throw new Error("项目名称不能为空");
  return {
    name,
    clientName: input.clientName?.trim() ?? "",
    address: input.address?.trim() ?? "",
    designerName: input.designerName?.trim() ?? "",
    phone: input.phone?.trim() ?? "",
    remark: input.remark?.trim() ?? "",
    headquarters: input.headquarters ?? false,
    organizationId: input.organizationId ?? null,
    organizationName: null,
    designSupplierId: input.designSupplierId || null,
    designSupplierName: null,
  };
}

function cloneProject(project: Project): Project {
  return { ...project };
}

export function createMockProjectRepository(
  options: MockProjectRepositoryOptions = {},
): ProjectRepository {
  const now = options.now ?? (() => new Date());
  const projects = (options.initialProjects ?? sampleProjects).map(cloneProject);
  let nextId = projects.length + 1;

  function nextCode(date: Date): string {
    const datePart = formatDate(date);
    const prefix = `XM-${datePart}-`;
    const sequence = projects.reduce((highest, project) => {
      if (!project.code.startsWith(prefix)) return highest;
      const current = Number(project.code.slice(prefix.length));
      return Number.isInteger(current) ? Math.max(highest, current) : highest;
    }, 0) + 1;
    return `${prefix}${String(sequence).padStart(3, "0")}`;
  }

  return {
    async list(search = ""): Promise<Project[]> {
      const keyword = search.trim().toLowerCase();
      return projects
        .filter((project) => !keyword || [
          project.code,
          project.name,
          project.address,
          project.designSupplierName ?? "",
        ].some((value) => value.toLowerCase().includes(keyword)))
        .map(cloneProject);
    },

    async getById(id: string): Promise<Project | null> {
      const project = projects.find((item) => item.id === id);
      return project ? cloneProject(project) : null;
    },

    async previewNextCode(): Promise<string> {
      return nextCode(now());
    },

    async create(input: CreateProjectInput): Promise<Project> {
      const timestamp = now();
      const code = input.code?.trim() || nextCode(timestamp);
      if (projects.some((project) => project.code === code)) {
        throw new Error("项目编号已存在");
      }
      const project: Project = {
        id: `project-${String(nextId).padStart(3, "0")}`,
        code,
        ...normalizeInput(input),
        createdAt: formatDateTime(timestamp),
        updatedAt: formatDateTime(timestamp),
      };
      nextId += 1;
      projects.unshift(project);
      return cloneProject(project);
    },

    async update(id: string, input: UpdateProjectInput): Promise<Project> {
      const index = projects.findIndex((item) => item.id === id);
      if (index === -1) throw new Error("项目不存在");
      const project = projects[index];
      const updated: Project = {
        ...project,
        ...normalizeInput(input),
        updatedAt: formatDateTime(now()),
      };
      projects[index] = updated;
      return cloneProject(updated);
    },
  };
}
