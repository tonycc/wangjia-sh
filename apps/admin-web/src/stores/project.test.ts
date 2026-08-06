import { beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import { useProjectStore } from "./project";

vi.mock("../projects/projectRepository", async () => {
  const { createMockProjectRepository } = await import("../projects/mockProjectRepository");
  return { projectRepository: createMockProjectRepository() };
});

describe("project store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("filters projects and updates its visible list after creating one", async () => {
    const store = useProjectStore();

    await store.loadProjects("云栖");
    expect(store.projects).toHaveLength(1);
    expect(store.projects[0].name).toBe("云栖样板间");

    await store.createProject({ name: "新建测试项目" });

    expect(store.projects[0].name).toBe("新建测试项目");
    expect(store.projects[0].code).toMatch(/^XM-\d{8}-\d{3}$/);
  });

  it("exposes a generated code preview for the creation form", async () => {
    const store = useProjectStore();

    await expect(store.previewNextCode()).resolves.toMatch(/^XM-\d{8}-\d{3}$/);
  });
});
