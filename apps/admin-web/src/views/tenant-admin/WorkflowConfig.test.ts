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
}));

const router = vi.hoisted(() => ({
  push: vi.fn(),
  replace: vi.fn(),
  query: {} as Record<string, string>,
  leaveGuards: [] as Array<() => unknown>,
}));

vi.mock("vue-router", () => ({
  useRoute: () => ({ query: router.query }),
  useRouter: () => ({ push: router.push, replace: router.replace }),
  onBeforeRouteLeave: (guard: () => unknown) => router.leaveGuards.push(guard),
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

function mountPage(definitionId = "def-1") {
  return mount(WorkflowConfig, {
    props: { definitionId },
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
    router.push.mockReset();
    router.replace.mockReset();
    router.query = {};
    router.leaveGuards = [];
    api.listWorkflowDefinitions.mockResolvedValue(flowList());
    mockDefinitions({ "def-1": definition(), "def-a": supplierDefinition() });
  });

  it("renders the default flow and its flow preview", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("当前版本 v3");
    const flowNodes = wrapper.findAll('[data-field="workflow-node"]');
    expect(flowNodes).toHaveLength(1);
    expect(flowNodes[0].text()).toContain("运营审核");
    expect(flowNodes[0].text()).toContain("运营 · 全部 3 人");
    expect(flowNodes[0].classes()).toContain("is-selected");
    expect(wrapper.get('[data-field="node-editor"]').text()).toContain("第 1 级节点配置");
    expect(api.getWorkflowDefinition).toHaveBeenCalledWith("def-1");
    expect(wrapper.get('[data-field="flow-title"]').text()).toBe("默认审批流");
    expect(wrapper.find('[data-field="workflow-enabled"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="delete-flow"]').exists()).toBe(false);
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

  it("clears designated approvers when the node role changes", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.updateWorkflowDefinition.mockResolvedValue(supplierDefinition({ version: 2 }));
    const wrapper = mountPage("def-a");
    await flushPromises();

    const select = (field: string) => wrapper.findAllComponents({ name: "ElSelect" })
      .find((item) => item.attributes("data-field") === field)!;
    const userSelect = select("node-users");
    expect(userSelect.props("modelValue")).toEqual(["user-1", "user-2"]);
    expect(userSelect.findAll(".stub-option").map((option) => option.text())).toEqual(["张三", "李四", "王五"]);

    select("node-role").vm.$emit("update:modelValue", "role-lead");
    await flushPromises();
    expect(wrapper.findAll('[data-field="workflow-node"]')[0].text()).toContain("运营主管 · 全部 1 人");

    select("node-users").vm.$emit("update:modelValue", ["user-9"]);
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

  it("opens a supplier flow with designated approvers on the node cards", async () => {
    const wrapper = mountPage("def-a");
    await flushPromises();

    expect(api.getWorkflowDefinition).toHaveBeenCalledWith("def-a");
    expect(wrapper.get('[data-field="flow-title"]').text()).toBe("供应商甲 · 独立审批流");
    expect(wrapper.find('[data-field="workflow-enabled"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="delete-flow"]').exists()).toBe(true);
    const flowNodes = wrapper.findAll('[data-field="workflow-node"]');
    expect(flowNodes[0].text()).toContain("运营 · 指定 张三、李四");
    expect(flowNodes[1].text()).toContain("运营主管 · 全部 1 人");
  });

  it("shows supplier flows read-only while the master switch is off", async () => {
    mockDefinitions({ "def-a": supplierDefinition({ master_enabled: false }) });
    const wrapper = mountPage("def-a");
    await flushPromises();

    expect(wrapper.get('[data-field="flow-readonly"]').text()).toContain("总开关已关闭");
    expect(wrapper.find('[data-field="node-editor"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="add-node"]').exists()).toBe(false);
    expect(wrapper.findAll('[data-field="workflow-node"]')).toHaveLength(2);
    expect(wrapper.get('[data-action="save-workflow"]').attributes("disabled")).toBeDefined();
  });

  it("creates a supplier flow from a copy of the default flow", async () => {
    router.query = { scope_id: "party-b", copy: "1" };
    api.listWorkflowScopeOptions.mockResolvedValue({
      scope_type: "brand_party",
      items: [{ id: "party-b", name: "供应商乙", status: "active", has_definition: false }],
    });
    api.createWorkflowDefinition.mockResolvedValue(supplierDefinition({
      id: "def-b",
      scope: { type: "brand_party", id: "party-b", name: "供应商乙", status: "active" },
    }));
    const wrapper = mountPage("");
    await flushPromises();

    expect(wrapper.get('[data-field="flow-title"]').text()).toBe("供应商乙 · 独立审批流");
    expect(wrapper.text()).toContain("新建流程，保存后生效");
    expect(wrapper.findAll('[data-field="workflow-node"]')[0].text()).toContain("运营审核");

    await wrapper.get('[data-action="save-workflow"]').trigger("click");
    await flushPromises();
    expect(api.createWorkflowDefinition).toHaveBeenCalledWith({
      biz_type: "material_product_listing",
      scope_type: "brand_party",
      scope_id: "party-b",
      nodes: [{ name: "运营审核", approver_role_id: "role-ops", approver_user_ids: [] }],
    });
    expect(router.replace).toHaveBeenCalledWith("/supply/settings/workflows/def-b");
  });

  it("starts an empty draft when not copying and rejects suppliers that already have a flow", async () => {
    router.query = { scope_id: "party-b", copy: "0" };
    api.listWorkflowScopeOptions.mockResolvedValue({
      scope_type: "brand_party",
      items: [{ id: "party-b", name: "供应商乙", status: "active", has_definition: false }],
    });
    let wrapper = mountPage("");
    await flushPromises();
    expect(wrapper.findAll('[data-field="workflow-node"]')).toHaveLength(0);
    expect(wrapper.get('[data-field="workflow-validation"]').text()).toContain("供应商流程至少需要 1 个审核节点");

    router.query = { scope_id: "party-a", copy: "1" };
    api.listWorkflowScopeOptions.mockResolvedValue({
      scope_type: "brand_party",
      items: [{ id: "party-a", name: "供应商甲", status: "active", has_definition: true }],
    });
    wrapper = mountPage("");
    await flushPromises();
    expect(wrapper.text()).toContain("「供应商甲」已有独立流程");
    expect(wrapper.find('[data-field="flow-title"]').exists()).toBe(false);
  });

  it("deletes a supplier flow after confirmation and returns to the list", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.deleteWorkflowDefinition.mockResolvedValue(flowList({ items: [flowList().items[0]] }));
    const wrapper = mountPage("def-a");
    await flushPromises();

    await wrapper.get('[data-action="delete-flow"]').trigger("click");
    await flushPromises();
    expect(api.deleteWorkflowDefinition).toHaveBeenCalledWith("def-a");
    expect(router.push).toHaveBeenCalledWith("/supply/settings/workflows");
  });

  it("asks before leaving with unsaved changes", async () => {
    const confirm = vi.spyOn(ElMessageBox, "confirm").mockRejectedValue("cancel");
    const wrapper = mountPage();
    await flushPromises();
    const guard = router.leaveGuards[router.leaveGuards.length - 1];

    expect(await guard()).toBe(true);
    await wrapper.get('input[data-field="node-name"]').setValue("运营初审");
    expect(await guard()).toBe(false);
    expect(confirm).toHaveBeenCalled();
  });
});
