import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WorkflowConfig from "./WorkflowConfig.vue";

const api = vi.hoisted(() => ({
  listWorkflowDefinitions: vi.fn(),
  getWorkflowDefinition: vi.fn(),
  updateWorkflowDefinition: vi.fn(),
  createWorkflowDefinition: vi.fn(),
  deleteWorkflowDefinition: vi.fn(),
  listWorkflowScopeOptions: vi.fn(),
  listInFlightInstances: vi.fn(),
  reassignWorkflowTask: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});

const roles = [
  {
    id: "role-ops", code: "project-ops", name: "运营", is_system: true, member_count: 3, has_review_permission: true, is_supplier_role: false, eligible: true,
    members: [{ id: "user-1", name: "张三" }, { id: "user-2", name: "李四" }, { id: "user-3", name: "王五" }],
  },
  {
    id: "role-lead", code: "lead", name: "运营主管", is_system: false, member_count: 1, has_review_permission: true, is_supplier_role: false, eligible: true,
    members: [{ id: "user-9", name: "赵主管" }],
  },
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
    master_enabled: true,
    scope: null,
    nodes: [{ step_order: 1, name: "运营审核", approver_role_id: "role-ops", approver_role_name: "运营" }],
    available_roles: roles,
    in_flight_count: 0,
    updated_at: "2026-12-04T02:00:00Z",
    ...overrides,
  };
}

const supplierScope = { type: "brand_party", id: "party-a", name: "供应商甲", status: "active" };

function flowList(overrides: Record<string, unknown> = {}) {
  return {
    biz_type: "material_product_listing",
    master_enabled: true,
    items: [
      { id: "def-1", scope: null, version: 3, enabled: true, node_count: 1, in_flight_count: 0, issues: [] },
      { id: "def-a", scope: supplierScope, version: 1, enabled: true, node_count: 2, in_flight_count: 1, issues: ["第 1 级节点指定人员已全部失效"] },
    ],
    ...overrides,
  };
}

function supplierDefinition(overrides: Record<string, unknown> = {}) {
  return definition({
    id: "def-a",
    version: 1,
    scope: supplierScope,
    nodes: [
      {
        step_order: 1,
        name: "品控审核",
        approver_role_id: "role-ops",
        approver_users: [{ id: "user-1", name: "张三", valid: true }, { id: "user-2", name: "李四", valid: true }],
      },
      { step_order: 2, name: "主管终审", approver_role_id: "role-lead" },
    ],
    in_flight_count: 1,
    ...overrides,
  });
}

function mockDefinitions(byId: Record<string, unknown>) {
  api.getWorkflowDefinition.mockImplementation((id: string) => Promise.resolve(byId[id]));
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
  afterEach(() => {
    vi.restoreAllMocks();
  });

  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.listWorkflowDefinitions.mockResolvedValue(flowList());
    mockDefinitions({ "def-1": definition(), "def-a": supplierDefinition() });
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
    expect(flowNodes[0].text()).toContain("运营 · 全部 3 人");
    expect(flowNodes[0].classes()).toContain("is-selected");
    expect(wrapper.get('[data-field="node-editor"]').text()).toContain("第 1 级节点配置");
    expect(wrapper.text()).toContain("APR-20261204-000001");
    expect(wrapper.text()).toContain("模板导入 · 示例供应商");
    expect(wrapper.get('[data-action="save-workflow"]').attributes("disabled")).toBeDefined();
  });

  it("only offers reviewer roles and blocks saving with an unassigned node", async () => {
    const wrapper = mountPage();
    await flushPromises();

    const options = wrapper.get('[data-field="node-role"]').findAll(".stub-option");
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
    mockDefinitions({ "def-1": definition({
      nodes: [
        { step_order: 1, name: "运营审核", approver_role_id: "role-ops" },
        { step_order: 2, name: "主管终审", approver_role_id: "role-lead" },
      ],
    }) });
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
    mockDefinitions({ "def-1": definition({
      nodes: [
        { step_order: 1, name: "运营审核", approver_role_id: "role-ops" },
        { step_order: 2, name: "主管终审", approver_role_id: "role-lead" },
      ],
    }) });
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
    mockDefinitions({ "def-1": definition({
      nodes: [{
        step_order: 1,
        name: "运营审核",
        approver_role_id: "role-ops",
        approver_users: [{ id: "user-1", name: "张三", valid: true }],
      }],
    }) });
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

  it("lists the default and supplier flows and opens a supplier flow", async () => {
    const wrapper = mountPage();
    await flushPromises();

    const items = wrapper.findAll('[data-field="flow-item"]');
    expect(items.map((item) => item.get(".workflow-flow-item-name").text())).toEqual(["默认流程", "供应商甲"]);
    expect(items[1].classes()).toContain("has-issue");
    expect(items[1].text()).toContain("指定人员已全部失效");

    await items[1].trigger("click");
    await flushPromises();
    expect(api.getWorkflowDefinition).toHaveBeenLastCalledWith("def-a");
    expect(wrapper.get('[data-field="flow-title"]').text()).toBe("供应商甲 · 独立审批流");
    expect(wrapper.find('[data-field="workflow-enabled"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="delete-flow"]').exists()).toBe(true);
    const flowNodes = wrapper.findAll('[data-field="workflow-node"]');
    expect(flowNodes[0].text()).toContain("运营 · 指定 张三、李四");
    expect(flowNodes[1].text()).toContain("运营主管 · 全部 1 人");
  });

  it("filters supplier flows by name", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[data-field="flow-keyword"]').setValue("乙");
    expect(wrapper.findAll('[data-field="flow-item"]')).toHaveLength(1);
    expect(wrapper.text()).toContain("没有匹配的供应商流程");
  });

  it("shows supplier flows read-only while the master switch is off", async () => {
    api.listWorkflowDefinitions.mockResolvedValue(flowList({ master_enabled: false }));
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.findAll('[data-field="flow-item"]')[1].trigger("click");
    await flushPromises();
    expect(wrapper.get('[data-field="flow-readonly"]').text()).toContain("总开关已关闭");
    expect(wrapper.find('[data-field="node-editor"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="add-node"]').exists()).toBe(false);
    expect(wrapper.findAll('[data-field="workflow-node"]')).toHaveLength(2);
  });

  it("clears designated approvers when the node role changes", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.updateWorkflowDefinition.mockResolvedValue(supplierDefinition({ version: 2 }));
    const wrapper = mountPage();
    await flushPromises();
    await wrapper.findAll('[data-field="flow-item"]')[1].trigger("click");
    await flushPromises();

    const selects = () => wrapper.get('[data-field="node-editor"]').findAllComponents({ name: "ElSelect" });
    const userSelect = selects().find((select) => select.attributes("data-field") === "node-users")!;
    expect(userSelect.props("modelValue")).toEqual(["user-1", "user-2"]);
    expect(userSelect.findAll(".stub-option").map((option) => option.text())).toEqual(["张三", "李四", "王五"]);

    selects().find((select) => select.attributes("data-field") === "node-role")!.vm.$emit("update:modelValue", "role-lead");
    await flushPromises();
    expect(wrapper.findAll('[data-field="workflow-node"]')[0].text()).toContain("运营主管 · 全部 1 人");

    selects().find((select) => select.attributes("data-field") === "node-users")!.vm.$emit("update:modelValue", ["user-9"]);
    await flushPromises();
    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    // 供应商流程不提交启用开关
    expect(api.updateWorkflowDefinition).toHaveBeenCalledWith("def-a", {
      nodes: [
        { name: "品控审核", approver_role_id: "role-lead", approver_user_ids: ["user-9"] },
        { name: "主管终审", approver_role_id: "role-lead", approver_user_ids: [] },
      ],
    });
  });

  it("flags approvers who left the role and blocks saving until removed", async () => {
    mockDefinitions({
      "def-1": definition({
        nodes: [{
          step_order: 1,
          name: "运营审核",
          approver_role_id: "role-ops",
          approver_users: [{ id: "user-1", name: "张三", valid: true }, { id: "user-gone", name: "离职员工", valid: false }],
        }],
      }),
    });
    api.updateWorkflowDefinition.mockResolvedValue(definition({ version: 4 }));
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[data-field="node-name"]').setValue("运营初审");
    const invalid = wrapper.get('[data-field="node-invalid-users"]');
    expect(invalid.text()).toContain("离职员工（已失效）");
    expect(wrapper.get('[data-field="workflow-validation"]').text()).toContain("存在已失效的审核人员");
    expect(wrapper.get('[data-action="save-workflow"]').attributes("disabled")).toBeDefined();

    await invalid.get(".el-tag__close").trigger("click");
    await flushPromises();
    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    expect(api.updateWorkflowDefinition).toHaveBeenCalledWith("def-1", {
      enabled: true,
      nodes: [{ name: "运营初审", approver_role_id: "role-ops", approver_user_ids: ["user-1"] }],
    });
  });

  it("creates a supplier flow from a copy of the default flow", async () => {
    api.listWorkflowScopeOptions.mockResolvedValue({
      scope_type: "brand_party",
      items: [
        { id: "party-a", name: "供应商甲", status: "active", has_definition: true },
        { id: "party-b", name: "供应商乙", status: "active", has_definition: false },
        { id: "party-c", name: "供应商丙", status: "inactive", has_definition: false },
      ],
    });
    api.createWorkflowDefinition.mockResolvedValue(supplierDefinition({
      id: "def-b",
      scope: { type: "brand_party", id: "party-b", name: "供应商乙", status: "active" },
    }));
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="create-flow"]').trigger("click");
    await flushPromises();
    const scopeSelect = wrapper.findAllComponents({ name: "ElSelect" })
      .find((select) => select.attributes("data-field") === "create-scope")!;
    expect(scopeSelect.findAll(".stub-option").map((option) => option.attributes("data-disabled"))).toEqual(["true", "false", "true"]);
    await wrapper.get('[data-action="confirm-create"]').trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("请选择供应商");

    scopeSelect.vm.$emit("update:modelValue", "party-b");
    await wrapper.get('[data-action="confirm-create"]').trigger("click");
    await flushPromises();
    expect(wrapper.get('[data-field="flow-title"]').text()).toBe("供应商乙 · 独立审批流");
    expect(wrapper.get('[data-field="flow-item-draft"]').text()).toContain("新建中");
    expect(wrapper.findAll('[data-field="workflow-node"]')[0].text()).toContain("运营审核");

    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    expect(api.createWorkflowDefinition).toHaveBeenCalledWith({
      biz_type: "material_product_listing",
      scope_type: "brand_party",
      scope_id: "party-b",
      nodes: [{ name: "运营审核", approver_role_id: "role-ops", approver_user_ids: [] }],
    });
    expect(api.listWorkflowDefinitions).toHaveBeenCalledTimes(2);
  });

  it("deletes a supplier flow after confirmation and returns to the default flow", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.deleteWorkflowDefinition.mockResolvedValue(flowList({ items: [flowList().items[0]] }));
    const wrapper = mountPage();
    await flushPromises();
    await wrapper.findAll('[data-field="flow-item"]')[1].trigger("click");
    await flushPromises();

    await wrapper.get('[data-action="delete-flow"]').trigger("click");
    await flushPromises();
    expect(api.deleteWorkflowDefinition).toHaveBeenCalledWith("def-a");
    expect(wrapper.get('[data-field="flow-title"]').text()).toBe("默认审批流");
    expect(wrapper.findAll('[data-field="flow-item"]')).toHaveLength(1);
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
    const wrapper = mountPage();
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
