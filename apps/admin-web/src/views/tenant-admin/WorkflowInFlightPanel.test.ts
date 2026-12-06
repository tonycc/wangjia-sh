import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { WorkflowRoleOption } from "../../api/workflow";
import WorkflowInFlightPanel from "./WorkflowInFlightPanel.vue";

const api = vi.hoisted(() => ({
  listInFlightInstances: vi.fn(),
  reassignWorkflowTask: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});

const roles: WorkflowRoleOption[] = [
  {
    id: "role-ops",
    code: "project-ops",
    name: "运营",
    is_system: true,
    member_count: 3,
    has_review_permission: true,
    is_supplier_role: false,
    eligible: true,
    members: [{ id: "user-1", name: "张三" }, { id: "user-2", name: "李四" }, { id: "user-3", name: "王五" }],
  },
  {
    id: "role-lead",
    code: "lead",
    name: "运营主管",
    is_system: false,
    member_count: 1,
    has_review_permission: true,
    is_supplier_role: false,
    eligible: true,
    members: [{ id: "user-9", name: "赵主管" }],
  },
  { id: "role-empty", code: "empty", name: "空角色", is_system: false, member_count: 0, has_review_permission: true, is_supplier_role: false, eligible: false, members: [] },
  { id: "role-supplier", code: "brand-party", name: "供应商", is_system: true, member_count: 5, has_review_permission: true, is_supplier_role: true, eligible: false, members: [] },
];

function mountPanel() {
  return mount(WorkflowInFlightPanel, {
    props: { roles },
    global: {
      plugins: [ElementPlus],
      stubs: {
        teleport: true,
        ElDialog: { template: "<div><slot /><slot name=\"footer\" /></div>" },
        ElSelect: {
          name: "ElSelect",
          props: ["modelValue"],
          emits: ["update:modelValue"],
          template: "<div class=\"stub-select\" v-bind=\"$attrs\"><slot /></div>",
        },
        ElOption: {
          props: ["label", "value", "disabled"],
          template: "<div class=\"stub-option\" :data-value=\"value\" :data-disabled=\"disabled ? 'true' : 'false'\">{{ label }}</div>",
        },
      },
    },
  });
}

describe("WorkflowInFlightPanel", () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.listInFlightInstances.mockResolvedValue({
      items: [{
        id: "wf-1",
        title: "12 月新品",
        status: "pending",
        current_step_order: 1,
        total_steps: 1,
        current_node_name: "运营审核",
        current_task_id: "task-1",
        current_assignee_role_id: "role-ops",
        current_assignee_role_name: "运营",
        applicant_name: "供应商小王",
        submitted_at: "2026-12-04T02:00:00Z",
        counts: { total: 4, pending: 4, approved: 0, rejected: 0, withdrawn: 0 },
        summary: { batch_no: "APR-20261204-000001", source_kind: "import", source_party_name: "示例供应商" },
      }],
      total: 1,
      page: 1,
      page_size: 20,
    });
  });

  it("reassigns an in-flight task with a reason", async () => {
    api.reassignWorkflowTask.mockResolvedValue({});
    const wrapper = mountPanel();
    await flushPromises();

    expect(wrapper.text()).toContain("APR-20261204-000001");
    expect(wrapper.text()).toContain("模板导入 · 示例供应商");

    await wrapper.get('[data-action="reassign"]').trigger("click");
    await flushPromises();
    const roleSelect = wrapper.findAllComponents({ name: "ElSelect" })
      .find((select) => select.attributes("data-field") === "reassign-role")!;
    const values = roleSelect.findAll(".stub-option").map((option) => option.attributes("data-value"));
    expect(values).toEqual(["role-ops", "role-lead", "role-empty"]);

    await wrapper.get('[data-action="confirm-reassign"]').trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("请选择接收角色");

    roleSelect.vm.$emit("update:modelValue", "role-lead");
    await wrapper.get('textarea[data-field="reassign-comment"]').setValue("原审核人休假");
    await wrapper.get('[data-action="confirm-reassign"]').trigger("click");
    await flushPromises();

    expect(api.reassignWorkflowTask).toHaveBeenCalledWith("task-1", {
      assignee_role_id: "role-lead",
      assignee_user_ids: [],
      comment: "原审核人休假",
    });
    expect(api.listInFlightInstances).toHaveBeenCalledTimes(2);
  });

  it("shows the matched flow and assignee mode for in-flight batches", async () => {
    api.listInFlightInstances.mockResolvedValue({
      items: [
        {
          id: "wf-2",
          title: "供应商甲新品",
          status: "pending",
          current_step_order: 1,
          total_steps: 2,
          current_node_name: "品控审核",
          current_task_id: "task-2",
          current_assignee_role_id: "role-ops",
          current_assignee_role_name: "运营",
          assignee_mode: "users",
          current_assignee_user_names: ["张三", "李四", "王五"],
          definition_scope_name: "供应商甲",
          submitted_at: "2026-12-04T02:00:00Z",
          counts: { total: 2, pending: 2, approved: 0, rejected: 0, withdrawn: 0 },
          summary: {},
        },
        {
          id: "wf-3",
          title: "失效批次",
          status: "pending",
          current_step_order: 1,
          total_steps: 1,
          current_node_name: "运营审核",
          current_task_id: "task-3",
          current_assignee_role_id: "role-ops",
          current_assignee_role_name: "运营",
          assignee_mode: "fallback",
          current_assignee_user_names: [],
          definition_scope_name: null,
          submitted_at: "2026-12-04T02:00:00Z",
          counts: { total: 1, pending: 1, approved: 0, rejected: 0, withdrawn: 0 },
          summary: {},
        },
      ],
      total: 2,
      page: 1,
      page_size: 20,
    });
    api.reassignWorkflowTask.mockResolvedValue({});
    const wrapper = mountPanel();
    await flushPromises();

    const text = wrapper.text();
    expect(text).toContain("供应商甲");
    expect(text).toContain("默认流程");
    expect(text).toContain("品控审核 · 运营 · 指定 张三等 3 人");
    expect(wrapper.findAll('[data-field="assignee-fallback"]')).toHaveLength(1);

    await wrapper.findAll('[data-action="reassign"]')[0].trigger("click");
    await flushPromises();
    const select = (field: string) => wrapper.findAllComponents({ name: "ElSelect" })
      .find((item) => item.attributes("data-field") === field)!;
    select("reassign-role").vm.$emit("update:modelValue", "role-ops");
    await flushPromises();
    expect(select("reassign-users").findAll(".stub-option").map((option) => option.text())).toEqual(["张三", "李四", "王五"]);
    select("reassign-users").vm.$emit("update:modelValue", ["user-3"]);
    await wrapper.get('textarea[data-field="reassign-comment"]').setValue("张三请假");
    await wrapper.get('[data-action="confirm-reassign"]').trigger("click");
    await flushPromises();
    expect(api.reassignWorkflowTask).toHaveBeenCalledWith("task-2", {
      assignee_role_id: "role-ops",
      assignee_user_ids: ["user-3"],
      comment: "张三请假",
    });
  });
});
