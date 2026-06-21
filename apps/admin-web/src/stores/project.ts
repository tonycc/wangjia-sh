import { defineStore } from "pinia";
import { ref } from "vue";
import { projectRepository } from "../projects/projectRepository";
import type { CreateProjectInput, Project, UpdateProjectInput } from "../projects/project.types";

export const useProjectStore = defineStore("project", () => {
  const projects = ref<Project[]>([]);
  const currentProject = ref<Project | null>(null);
  const keyword = ref("");
  const listLoading = ref(false);
  const detailLoading = ref(false);
  const error = ref("");

  async function loadProjects(search = keyword.value) {
    listLoading.value = true;
    error.value = "";
    keyword.value = search;
    try {
      projects.value = await projectRepository.list(search);
    } catch (err) {
      error.value = err instanceof Error ? err.message : "加载项目失败";
    } finally {
      listLoading.value = false;
    }
  }

  async function loadProject(id: string) {
    detailLoading.value = true;
    error.value = "";
    try {
      currentProject.value = await projectRepository.getById(id);
      if (!currentProject.value) error.value = "项目不存在";
    } catch (err) {
      error.value = err instanceof Error ? err.message : "加载项目失败";
      currentProject.value = null;
    } finally {
      detailLoading.value = false;
    }
  }

  async function previewNextCode(): Promise<string> {
    return projectRepository.previewNextCode();
  }

  async function createProject(input: CreateProjectInput): Promise<Project> {
    const project = await projectRepository.create(input);
    keyword.value = "";
    await loadProjects();
    return project;
  }

  async function updateProject(id: string, input: UpdateProjectInput): Promise<Project> {
    const project = await projectRepository.update(id, input);
    currentProject.value = project;
    await loadProjects();
    return project;
  }

  return {
    projects,
    currentProject,
    keyword,
    listLoading,
    detailLoading,
    error,
    loadProjects,
    loadProject,
    previewNextCode,
    createProject,
    updateProject,
  };
});
