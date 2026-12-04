import ElementPlus, { ElMessageBox, ElTable } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProductReviewList from "./ProductReviewList.vue";

const api = vi.hoisted(() => ({
  listWorkflowTasks: vi.fn(),
  batchWorkflowTaskAction: vi.fn(),
  getWorkflowInstance: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});

vi.mock("../../stores/identity", () => ({
  useIdentityStore: () => ({ hasPermission: () => true, hasModule: () => true }),
}));

function row(id: string, overrides: Record<string, unknown> = {}) {
  return {
    id: `wf-${id}`,
    biz_type: "material_product_listing",
    target_type: "material_approval_batch",
    target_id: `apr-${id}`,
    title: `批次 ${id}`,
    status: "pending",
    current_step_order: 1,
    total_steps: 2,
    current_node_name: "运营审核",
    current_task_id: `task-${id}`,
    current_assignee_role_id: "role-1",
    current_assignee_role_name: "运营",
    applicant_id: "u-1",
    applicant_name: "供应商小王",
    submitted_at: "2026-12-04T02:00:00Z",
    completed_at: null,
    reject_reason: null,
    counts: { total: 3, pending: 3, approved: 0, rejected: 0, withdrawn: 0 },
    can_review: true,
    can_withdraw: false,
    summary: {
      batch_no: `APR-20261204-00000${id}`,
      source_kind: "manual",
      source_party_name: "示例供应商",
      sample_names: ["岩板餐桌", "实木椅"],
    },
    ...overrides,
  };
}

function mountPage() {
  return mount(ProductReviewList, {
    global: { plugins: [ElementPlus], stubs: { teleport: true } },
  });
}

describe("ProductReviewList", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    Object.values(api).forEach((mock) => mock.mockReset());
    api.listWorkflowTasks.mockResolvedValue({
      items: [row("1"), row("2", { can_review: false })],
      total: 2,
      page: 1,
      page_size: 20,
      tab_counts: { pending: 2, handled: 4, all: 6 },
    });
  });

  it("lists pending batches with tab counts", async () => {
    const wrapper = mountPage();
    await flushPromises();

    expect(api.listWorkflowTasks).toHaveBeenCalledWith(expect.objectContaining({ tab: "pending", page: 1, page_size: 20 }));
    expect(wrapper.get('[data-tab="pending"] .tab-count').text()).toBe("2");
    expect(wrapper.get('[data-tab="handled"] .tab-count').text()).toBe("4");
    expect(wrapper.text()).toContain("APR-20261204-000001");
    expect(wrapper.text()).toContain("包含：岩板餐桌、实木椅 等共 3 款");
    expect(wrapper.text()).toContain("节点 1/2：运营审核（运营）");
    expect(wrapper.find('[data-action="review"]').exists()).toBe(true);
    expect(wrapper.find('[data-action="view"]').exists()).toBe(true);
  });

  it("shows designated reviewers and the fallback notice on the node column", async () => {
    api.listWorkflowTasks.mockResolvedValue({
      items: [
        row("1", { assignee_mode: "users", current_assignee_user_names: ["张三", "李四"] }),
        row("2", { assignee_mode: "fallback", current_assignee_user_names: [] }),
      ],
      total: 2,
      page: 1,
      page_size: 20,
      tab_counts: { pending: 2, handled: 0, all: 2 },
    });
    const wrapper = mountPage();
    await flushPromises();

    expect(wrapper.text()).toContain("节点 1/2：运营审核（运营 · 指定 张三、李四）");
    expect(wrapper.text()).toContain("指定人员已失效，已放开给整个角色");
  });

  it("switches tabs and filters by source kind", async () => {
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-tab="handled"]').trigger("click");
    await flushPromises();
    expect(api.listWorkflowTasks).toHaveBeenLastCalledWith(expect.objectContaining({ tab: "handled", page: 1 }));
  });

  it("batch-approves only reviewable selections and reports failures", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.batchWorkflowTaskAction.mockResolvedValue({
      succeeded: [],
      failed: [{ task_id: "task-1", code: "TASK_ALREADY_HANDLED", message: "任务已被他人处理" }],
    });
    const wrapper = mountPage();
    await flushPromises();

    wrapper.findComponent(ElTable).vm.$emit("selection-change", [row("1"), row("2", { can_review: false })]);
    await flushPromises();
    expect(wrapper.get('[data-field="batch-bar"]').text()).toContain("已选中 1 个待审核批次");

    await wrapper.get('[data-action="batch-approve"]').trigger("click");
    await flushPromises();
    expect(api.batchWorkflowTaskAction).toHaveBeenCalledWith({ task_ids: ["task-1"], action: "approve", comment: null });
    expect(wrapper.text()).toContain("批次 1：任务已被他人处理");
  });

  it("requires a reason for batch rejection", async () => {
    vi.spyOn(ElMessageBox, "prompt").mockResolvedValue({ value: " 资料不全 ", action: "confirm" } as never);
    api.batchWorkflowTaskAction.mockResolvedValue({ succeeded: ["task-1"], failed: [] });
    const wrapper = mountPage();
    await flushPromises();

    wrapper.findComponent(ElTable).vm.$emit("selection-change", [row("1")]);
    await flushPromises();
    await wrapper.get('[data-action="batch-reject"]').trigger("click");
    await flushPromises();

    expect(api.batchWorkflowTaskAction).toHaveBeenCalledWith({ task_ids: ["task-1"], action: "reject", comment: "资料不全" });
  });

  it("opens the review drawer for a row", async () => {
    api.getWorkflowInstance.mockResolvedValue({
      ...row("1"),
      definition_version: 1,
      steps: [],
      tasks: [],
      actions: [],
      items: [],
    });
    const wrapper = mountPage();
    await flushPromises();

    await wrapper.get('[data-action="review"]').trigger("click");
    await flushPromises();
    expect(api.getWorkflowInstance).toHaveBeenCalledWith("wf-1");
  });
});
