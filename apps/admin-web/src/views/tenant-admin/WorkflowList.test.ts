import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WorkflowList from "./WorkflowList.vue";

const push = vi.hoisted(() => vi.fn());
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));

const api = vi.hoisted(() => ({
  listWorkflowDefinitions: vi.fn(),
  getWorkflowDefinition: vi.fn(),
  deleteWorkflowDefinition: vi.fn(),
  listWorkflowScopeOptions: vi.fn(),
  listInFlightInstances: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});

const supplierScope = { type: "brand_party", id: "party-a", name: "供应商甲", status: "active" };

function flowList(overrides: Record<string, unknown> = {}) {
  return {
    biz_type: "material_product_listing",
    master_enabled: true,
    items: [
      { id: "def-1", scope: null, version: 3, enabled: true, node_count: 1, in_flight_count: 0, issues: [], updated_at: "2026-12-04T02:00:00Z" },
      { id: "def-a", scope: supplierScope, version: 1, enabled: true, node_count: 2, in_flight_count: 1, issues: ["第 1 级节点：指定人员已全部失效，当前由整个角色审批"] },
      { id: "def-c", scope: { type: "brand_party", id: "party-c", name: "供应商丙", status: "inactive" }, version: 2, enabled: true, node_count: 1, in_flight_count: 0, issues: ["适用对象已停用或已删除，该流程暂不参与匹配"] },
    ],
    ...overrides,
  };
}

function mountPage() {
  return mount(WorkflowList, {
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

describe("WorkflowList", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    push.mockReset();
    api.listWorkflowDefinitions.mockResolvedValue(flowList());
  });

  it("lists the default flow first with unified status, issues and hides in-flight panel", async () => {
    const wrapper = mountPage();
    await flushPromises();

    const tableBody = wrapper.get(".el-table__body");
    const names = tableBody.findAll('[data-field="flow-name"]').map((cell) => cell.text());
    expect(names).toEqual(["默认流程默认", "供应商甲供应商专属", "供应商丙供应商专属"]);
    expect(tableBody.findAll('[data-field="flow-status"]').map((cell) => cell.text()))
      .toEqual(["生效中", "生效中", "未生效 · 供应商已停用"]);
    expect(tableBody.findAll('[data-field="flow-issues"]')).toHaveLength(2);
    expect(wrapper.get('[data-field="master-status"]').text()).toContain("审批已启用");
    // 默认流程不可删除
    expect(tableBody.findAll('[data-action="delete-flow"]')).toHaveLength(2);
    // 不再展示在途批次监控与转交模块，也不发起多余请求
    expect(wrapper.text()).not.toContain("在途批次监控与转交");
    expect(api.listInFlightInstances).not.toHaveBeenCalled();
    expect(api.getWorkflowDefinition).not.toHaveBeenCalled();

    await tableBody.findAll('[data-action="edit-flow"]')[1].trigger("click");
    expect(push).toHaveBeenCalledWith("/supply/settings/workflows/def-a");
  });

  it("filters supplier flows by name but keeps the default flow", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('input[data-field="flow-keyword"]').setValue("丙");
    await wrapper.get('input[data-field="flow-keyword"]').trigger("keyup.enter");
    const tableBody = wrapper.get(".el-table__body");
    expect(tableBody.findAll('[data-field="flow-name"]').map((cell) => cell.text()))
      .toEqual(["默认流程默认", "供应商丙供应商专属"]);
  });

  it("marks supplier flows inactive and blocks creating while the master switch is off", async () => {
    api.listWorkflowDefinitions.mockResolvedValue(flowList({
      master_enabled: false,
      items: flowList().items.map((item) => (item.scope ? item : { ...item, enabled: false })),
    }));
    const wrapper = mountPage();
    await flushPromises();

    const tableBody = wrapper.get(".el-table__body");
    expect(tableBody.findAll('[data-field="flow-status"]').map((cell) => cell.text()))
      .toEqual(["已关闭 · 全部免审", "未生效 · 总开关关闭", "未生效 · 总开关关闭"]);
    expect(wrapper.get('[data-action="create-flow"]').attributes("disabled")).toBeDefined();
  });

  it("opens a draft for the chosen supplier", async () => {
    api.listWorkflowScopeOptions.mockResolvedValue({
      scope_type: "brand_party",
      items: [
        { id: "party-a", name: "供应商甲", status: "active", has_definition: true },
        { id: "party-b", name: "供应商乙", status: "active", has_definition: false },
        { id: "party-c", name: "供应商丙", status: "inactive", has_definition: true },
      ],
    });
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="create-flow"]').trigger("click");
    await flushPromises();
    const scopeSelect = wrapper.findAllComponents({ name: "ElSelect" })
      .find((select) => select.attributes("data-field") === "create-scope")!;
    expect(scopeSelect.findAll(".stub-option").map((option) => option.attributes("data-disabled"))).toEqual(["true", "false", "true"]);
    await wrapper.get('[data-action="confirm-create"]').trigger("click");
    expect(wrapper.text()).toContain("请选择供应商");

    scopeSelect.vm.$emit("update:modelValue", "party-b");
    await flushPromises();
    await wrapper.get('[data-action="confirm-create"]').trigger("click");
    expect(push).toHaveBeenCalledWith({
      path: "/supply/settings/workflows/new",
      query: { scope_id: "party-b", copy: "1" },
    });
  });

  it("deletes a supplier flow after confirmation", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.deleteWorkflowDefinition.mockResolvedValue(flowList({ items: [flowList().items[0], flowList().items[2]] }));
    const wrapper = mountPage();
    await flushPromises();

    const tableBody = wrapper.get(".el-table__body");
    await tableBody.findAll('[data-action="delete-flow"]')[0].trigger("click");
    await flushPromises();
    expect(api.deleteWorkflowDefinition).toHaveBeenCalledWith("def-a");
    expect(tableBody.findAll('[data-field="flow-name"]').map((cell) => cell.text()))
      .toEqual(["默认流程默认", "供应商丙供应商专属"]);
  });
});
