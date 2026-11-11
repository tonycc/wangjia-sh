import { describe, expect, it } from "vitest";
import { companyOptions, type OrganizationTree } from "./organization";

function tree(nodes: OrganizationTree["nodes"], canSelectHeadquarters = false): OrganizationTree {
  return { nodes, can_select_headquarters: canSelectHeadquarters };
}

describe("companyOptions", () => {
  it("lists a project company and its children when no branch is visible", () => {
    const options = companyOptions(tree([
      {
        id: "project-a",
        kind: "project",
        name: "浦东项目",
        status: "active",
        parent_id: "hidden-branch",
        remark: null,
        direct_member_count: 0,
      },
      {
        id: "project-b",
        kind: "project",
        name: "周浦",
        status: "active",
        parent_id: "project-a",
        remark: null,
        direct_member_count: 0,
      },
    ]));

    expect(options.map((option) => option.label)).toEqual(["浦东项目", "浦东项目 / 周浦"]);
  });

  it("does not list the same nested company twice", () => {
    const options = companyOptions(tree([
      {
        id: "branch-a",
        kind: "branch",
        name: "华东",
        status: "active",
        parent_id: null,
        remark: null,
        direct_member_count: 0,
      },
      {
        id: "project-a",
        kind: "project",
        name: "上海",
        status: "active",
        parent_id: "branch-a",
        remark: null,
        direct_member_count: 0,
      },
    ], true));

    expect(options.map((option) => option.value)).toEqual(["branch-a", "project-a"]);
  });
});
