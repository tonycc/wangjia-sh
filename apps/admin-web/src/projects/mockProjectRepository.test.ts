import { describe, expect, it } from "vitest";
import { createMockProjectRepository } from "./mockProjectRepository";

describe("MockProjectRepository", () => {
  it("creates sequential project codes on the same day", async () => {
    const repository = createMockProjectRepository({
      now: () => new Date("2026-06-21T08:00:00+08:00"),
      initialProjects: [],
    });

    const first = await repository.create({ name: "云栖样板间" });
    const second = await repository.create({ name: "望江府改造" });

    expect(first.code).toBe("XM-20260621-001");
    expect(second.code).toBe("XM-20260621-002");
  });

  it("resets the project code sequence on a new day", async () => {
    let now = new Date("2026-06-21T08:00:00+08:00");
    const repository = createMockProjectRepository({
      now: () => now,
      initialProjects: [],
    });

    await repository.create({ name: "首日项目" });
    now = new Date("2026-06-22T08:00:00+08:00");
    const nextDay = await repository.create({ name: "次日项目" });

    expect(nextDay.code).toBe("XM-20260622-001");
  });

  it("previews the next generated project code without creating a project", async () => {
    const repository = createMockProjectRepository({
      now: () => new Date("2026-06-21T08:00:00+08:00"),
      initialProjects: [],
    });

    expect(await repository.previewNextCode()).toBe("XM-20260621-001");
    expect(await repository.list()).toHaveLength(0);
  });

  it("searches projects by code, name, or address", async () => {
    const repository = createMockProjectRepository();

    await expect(repository.list("XM-20260618-001")).resolves.toHaveLength(1);
    await expect(repository.list("西湖区")).resolves.toHaveLength(1);
    await expect(repository.list("云栖样板间")).resolves.toHaveLength(1);
    await expect(repository.list("王女士")).resolves.toHaveLength(0);
  });

  it("uses a manually entered project code when creating a project", async () => {
    const repository = createMockProjectRepository({ initialProjects: [] });

    const project = await repository.create({ code: "CUSTOM-001", name: "手工编号项目" });

    expect(project.code).toBe("CUSTOM-001");
  });

  it("rejects a duplicate manually entered project code", async () => {
    const repository = createMockProjectRepository();

    await expect(repository.create({ code: "XM-20260618-001", name: "重复编号项目" }))
      .rejects.toThrow("项目编号已存在");
  });

  it("rejects a project without a name", async () => {
    const repository = createMockProjectRepository({ initialProjects: [] });

    await expect(repository.create({ name: "  " })).rejects.toThrow("项目名称不能为空");
  });

  it("keeps the project code unchanged when updating a project", async () => {
    const repository = createMockProjectRepository({
      now: () => new Date("2026-06-21T08:00:00+08:00"),
      initialProjects: [],
    });
    const project = await repository.create({ name: "原项目名" });

    const updated = await repository.update(project.id, { name: "更新后的项目名" });

    expect(updated.code).toBe("XM-20260621-001");
    expect(updated.name).toBe("更新后的项目名");
  });
});
