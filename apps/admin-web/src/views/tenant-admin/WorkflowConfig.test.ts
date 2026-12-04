import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import WorkflowConfig from "./WorkflowConfig.vue";

const api = vi.hoisted(() => ({
  getDefaultWorkflowDefinition: vi.fn(),
  updateWorkflowDefinition: vi.fn(),
  listInFlightInstances: vi.fn(),
  reassignWorkflowTask: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});

const roles = [
  { id: "role-ops", code: "project-ops", name: "运营", is_system: true, member_count: 3, has_review_permission: true, is_supplier_role: false, eligible: true },
  { id: "role-lead", code: "lead", name: "运营主管", is_system: false, member_count: 1, has_review_permission: true, is_supplier_role: false, eligible: true },
  { id: "role-empty", code: "empty", name: "空角色", is_system: false, member_count: 0, has_review_permission: true, is_supplier_role: false, eligible: false },
  { id: "role-supplier", code: "brand-party", name: "供应商", is_system: true, member_count: 5, has_review_permission: true, is_supplier_role: true, eligible: false },
];

function definition(overrides: Record<string, unknown> = {}) {
  return {
    id: "def-1",
    biz_type: "material_product_listing",
    name: "产品上架审批",
    version: 3,
    enabled: true,
    nodes: [{ step_order: 1, name: "运营审核", approver_role_id: "role-ops", approver_role_name: "运营" }],
    available_roles: roles,
    in_flight_count: 0,
    updated_at: "2026-12-04T02:00:00Z",
    ...overrides,
  };
}

function mountPage() {
  return mount(WorkflowConfig, {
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

describe("WorkflowConfig", () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.getDefaultWorkflowDefinition.mockResolvedValue(definition());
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

  it("renders the definition, flow preview and in-flight batches", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("当前版本 v3");
    const flowNodes = wrapper.findAll('[data-field="workflow-node"]');
    expect(flowNodes).toHaveLength(1);
    expect(flowNodes[0].text()).toContain("运营审核");
    expect(flowNodes[0].text()).toContain("运营 · 3 人");
    expect(flowNodes[0].classes()).toContain("is-selected");
    expect(wrapper.get('[data-field="node-editor"]').text()).toContain("第 1 级节点配置");
    expect(wrapper.text()).toContain("APR-20261204-000001");
    expect(wrapper.text()).toContain("模板导入 · 示例供应商");
    expect(wrapper.get('[data-action="save-workflow"]').attributes("disabled")).toBeDefined();
  });

  it("only offers reviewer roles and blocks saving with an unassigned node", async () => {
    const wrapper = mountPage();
    await flushPromises();

    const options = wrapper.get('[data-field="node-editor"]').findAll(".stub-option");
    expect(options.map((option) => option.text())).toEqual(["运营（3 人）", "运营主管（1 人）", "空角色（0 人）"]);
    expect(options[2].attributes("data-disabled")).toBe("true");

    await wrapper.get('[data-action="add-node"]').trigger("click");
    await flushPromises();
    expect(wrapper.get('[data-field="node-editor"]').text()).toContain("第 2 级节点配置");
    expect(wrapper.findAll('[data-field="workflow-node"]')[1].classes()).toEqual(expect.arrayContaining(["is-selected", "is-invalid"]));
    expect(wrapper.get('[data-field="workflow-validation"]').text()).toContain("第 2 级节点：请选择审核角色");
    expect(wrapper.get('[data-action="save-workflow"]').attributes("disabled")).toBeDefined();
  });

  it("saves the edited node list", async () => {
    api.updateWorkflowDefinition.mockResolvedValue(definition({
      version: 4,
      nodes: [
        { step_order: 1, name: "运营审核", approver_role_id: "role-ops" },
        { step_order: 2, name: "主管终审", approver_role_id: "role-lead" },
      ],
    }));
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="add-node"]').trigger("click");
    await flushPromises();
    const editor = wrapper.get('[data-field="node-editor"]');
    await editor.get('input[data-field="node-name"]').setValue("主管终审");
    editor.findComponent({ name: "ElSelect" }).vm.$emit("update:modelValue", "role-lead");
    await flushPromises();
    expect(wrapper.findAll('[data-field="workflow-node"]')[1].text()).toContain("主管终审");

    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    expect(api.updateWorkflowDefinition).toHaveBeenCalledWith("def-1", {
      enabled: true,
      nodes: [
        { name: "运营审核", approver_role_id: "role-ops", approver_user_ids: [] },
        { name: "主管终审", approver_role_id: "role-lead", approver_user_ids: [] },
      ],
    });
    expect(wrapper.text()).toContain("当前版本 v4");
  });

  it("edits the node clicked in the flow and keeps selection when reordering", async () => {
    api.getDefaultWorkflowDefinition.mockResolvedValue(definition({
      nodes: [
        { step_order: 1, name: "运营审核", approver_role_id: "role-ops" },
        { step_order: 2, name: "主管终审", approver_role_id: "role-lead" },
      ],
    }));
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.findAll('[data-action="select-node"]')[1].trigger("click");
    const editor = () => wrapper.get('[data-field="node-editor"]');
    expect(editor().text()).toContain("第 2 级节点配置");
    expect((editor().get('input[data-field="node-name"]').element as HTMLInputElement).value).toBe("主管终审");
    expect(editor().get('[data-action="move-next"]').attributes("disabled")).toBeDefined();

    await editor().get('[data-action="move-prev"]').trigger("click");
    const names = () => wrapper.findAll('[data-field="workflow-node"]').map((node) => node.text());
    expect(names()[0]).toContain("主管终审");
    expect(editor().text()).toContain("第 1 级节点配置");
    expect(wrapper.findAll('[data-field="workflow-node"]')[0].classes()).toContain("is-selected");

    await editor().get('[data-action="remove-node"]').trigger("click");
    expect(names()).toHaveLength(1);
    expect(names()[0]).toContain("运营审核");
    expect(wrapper.findAll('[data-field="workflow-node"]')[0].classes()).toContain("is-selected");
  });

  it("positions the node editor under the selected flow node", async () => {
    api.getDefaultWorkflowDefinition.mockResolvedValue(definition({
      nodes: [
        { step_order: 1, name: "运营审核", approver_role_id: "role-ops" },
        { step_order: 2, name: "主管终审", approver_role_id: "role-lead" },
      ],
    }));
    const rects: Record<string, { left: number; width: number }> = {
      track: { left: 100, width: 1000 },
      node0: { left: 200, width: 140 },
      node1: { left: 900, width: 140 },
    };
    const rectSpy = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const key = this.classList.contains("workflow-flow-track")
        ? "track"
        : this.dataset.action === "select-node"
          ? `node${[...this.parentElement!.querySelectorAll('[data-action="select-node"]')].indexOf(this)}`
          : "";
      const rect = rects[key] ?? { left: 0, width: 0 };
      return { ...rect, top: 0, height: 40, right: rect.left + rect.width, bottom: 40, x: rect.left, y: 0, toJSON: () => ({}) } as DOMRect;
    });
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.findAll('[data-action="select-node"]')[0].trigger("click");
    await flushPromises();
    // 第 1 个节点靠左：配置框贴左边，小三角对准节点中心（200 + 70 - 100 = 170）
    let style = wrapper.get('[data-field="node-editor"]').attributes("style");
    expect(style).toContain("margin-left: 0px");
    expect(style).toContain("--caret-left: 170px");

    await wrapper.findAll('[data-action="select-node"]')[1].trigger("click");
    await flushPromises();
    // 第 2 个节点中心 870 超出右侧可居中范围：配置框贴右（1000 - 480 = 520），小三角 870 - 520 = 350
    style = wrapper.get('[data-field="node-editor"]').attributes("style");
    expect(style).toContain("margin-left: 520px");
    expect(style).toContain("--caret-left: 350px");
    rectSpy.mockRestore();
  });

  it("keeps existing designated approvers when the role is unchanged", async () => {
    api.getDefaultWorkflowDefinition.mockResolvedValue(definition({
      nodes: [{
        step_order: 1,
        name: "运营审核",
        approver_role_id: "role-ops",
        approver_users: [{ id: "user-1", name: "张三", valid: true }],
      }],
    }));
    api.updateWorkflowDefinition.mockResolvedValue(definition({ version: 4 }));
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[data-field="node-name"]').setValue("运营初审");
    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    expect(api.updateWorkflowDefinition).toHaveBeenCalledWith("def-1", {
      enabled: true,
      nodes: [{ name: "运营初审", approver_role_id: "role-ops", approver_user_ids: ["user-1"] }],
    });
  });

  it("confirms before disabling the workflow", async () => {
    const confirm = vi.spyOn(ElMessageBox, "confirm").mockRejectedValue("cancel");
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-field="workflow-enabled"]').trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("自动免审");
    expect(wrapper.find('[data-field="workflow-node"]').exists()).toBe(false);
    expect(wrapper.find('[data-field="node-editor"]').exists()).toBe(false);
    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    expect(confirm).toHaveBeenCalled();
    expect(api.updateWorkflowDefinition).not.toHaveBeenCalled();
  });

  it("reassigns an in-flight task with a reason", async () => {
    api.reassignWorkflowTask.mockResolvedValue({});
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="reassign"]').trigger("click");
    await flushPromises();
    const roleSelect = wrapper.findAllComponents({ name: "ElSelect" })
      .find((select) => select.attributes("data-field") === "reassign-role")!;
    const values = roleSelect.findAll(".stub-option").map((option) => option.attributes("data-value"));
    expect(values).toEqual(["role-lead", "role-empty"]);

    await wrapper.get('[data-action="confirm-reassign"]').trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("请选择接收角色");

    roleSelect.vm.$emit("update:modelValue", "role-lead");
    await wrapper.get('textarea[data-field="reassign-comment"]').setValue("原审核人休假");
    await wrapper.get('[data-action="confirm-reassign"]').trigger("click");
    await flushPromises();

    expect(api.reassignWorkflowTask).toHaveBeenCalledWith("task-1", {
      assignee_role_id: "role-lead",
      comment: "原审核人休假",
    });
    expect(api.listInFlightInstances).toHaveBeenCalledTimes(2);
  });
});
