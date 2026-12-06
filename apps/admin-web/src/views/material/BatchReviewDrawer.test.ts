import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiClientError } from "../../api/client";
import BatchReviewDrawer from "./BatchReviewDrawer.vue";

const api = vi.hoisted(() => ({
  getWorkflowInstance: vi.fn(),
  approveWorkflowTask: vi.fn(),
  rejectWorkflowTask: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});

function item(id: string, name: string, status = "pending") {
  return {
    id: `item-${id}`,
    target_type: "material_product",
    target_id: id,
    item_status: status,
    reject_reason: status === "rejected" ? "规格不符" : null,
    snapshot: {
      name,
      code: `code-${id}`,
      model: `M-${id}`,
      brand_name: "示例品牌",
      category_name: "主材",
      price: "¥10.00",
      unit: "件",
      is_delivery_standard: true,
      is_centralized: false,
      remark: "首单样品",
      image_url: null,
    },
  };
}

function detail(overrides: Record<string, unknown> = {}) {
  return {
    id: "wf-1",
    biz_type: "material_product_listing",
    target_type: "material_approval_batch",
    target_id: "apr-1",
    title: "12 月新品",
    status: "pending",
    current_step_order: 1,
    total_steps: 2,
    current_node_name: "运营审核",
    current_task_id: "task-1",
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
    summary: { batch_no: "APR-20261204-000001", source_kind: "import", source_party_name: "示例供应商" },
    definition_version: 2,
    steps: [
      { step_order: 1, name: "运营审核", approver_role_id: "role-1", approver_role_name: "运营", state: "current" },
      { step_order: 2, name: "终审", approver_role_id: "role-2", approver_role_name: "主管", state: "upcoming" },
    ],
    tasks: [],
    actions: [{
      id: "act-1",
      action: "submit",
      actor_id: "u-1",
      actor_name: "供应商小王",
      actor_role: "供应商",
      comment: null,
      created_at: "2026-12-04T02:00:00Z",
    }],
    items: [item("p1", "岩板餐桌"), item("p2", "实木椅"), item("p3", "吊灯")],
    ...overrides,
  };
}

function mountDrawer() {
  return mount(BatchReviewDrawer, {
    props: { instanceId: "wf-1" },
    global: {
      plugins: [ElementPlus],
      stubs: {
        teleport: true,
        ElDrawer: { template: "<div><slot /><slot name=\"footer\" /></div>" },
      },
    },
  });
}

function rejectRadio(wrapper: ReturnType<typeof mountDrawer>, index: number) {
  const group = wrapper.get(".el-table__body").findAll('[data-field="item-decision"]')[index];
  return group.findAll("input").find((input) => (input.element as HTMLInputElement).value === "reject")!;
}

describe("BatchReviewDrawer", () => {
  beforeEach(() => {
    Object.values(api).forEach((mock) => mock.mockReset());
    api.getWorkflowInstance.mockResolvedValue(detail());
  });

  it("renders batch meta, steps, items and timeline", async () => {
    const wrapper = mountDrawer();
    await flushPromises();

    expect(api.getWorkflowInstance).toHaveBeenCalledWith("wf-1");
    expect(wrapper.find(".data-table").exists()).toBe(true);
    expect(wrapper.text()).toContain("APR-20261204-000001");
    expect(wrapper.text()).toContain("模板导入");
    expect(wrapper.text()).toContain("岩板餐桌");
    expect(wrapper.text()).toContain("¥10.00 / 件");
    expect(wrapper.text()).toContain("首单样品");
    expect(wrapper.text()).toContain("提交审核 · 供应商小王");
    expect(wrapper.get('[data-action="approve-batch"]').text()).toBe("整批通过");
  });

  it("approves partially with per-item reject reasons", async () => {
    api.approveWorkflowTask.mockResolvedValue(detail({ status: "pending", can_review: false }));
    const wrapper = mountDrawer();
    await flushPromises();

    await rejectRadio(wrapper, 1).setValue(true);
    await flushPromises();
    expect(wrapper.get('[data-action="approve-batch"]').text()).toBe("确认部分通过（通过 2 款，驳回 1 款）");

    await wrapper.get('[data-action="approve-batch"]').trigger("click");
    await flushPromises();
    expect(api.approveWorkflowTask).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("还有 1 款驳回产品未填写驳回原因");

    await wrapper.get('.el-table__body input[data-field="item-reject-reason"]').setValue("报价超标");
    await wrapper.get('[data-action="approve-batch"]').trigger("click");
    await flushPromises();
    expect(api.approveWorkflowTask).toHaveBeenCalledWith("task-1", {
      comment: null,
      rejected_items: [{ target_id: "p2", reason: "报价超标" }],
    });
    expect(wrapper.emitted("updated")).toHaveLength(1);
  });

  it("disables approve when every pending item is rejected", async () => {
    const wrapper = mountDrawer();
    await flushPromises();
    for (const index of [0, 1, 2]) {
      await rejectRadio(wrapper, index).setValue(true);
    }
    await flushPromises();
    expect(wrapper.get('[data-action="approve-batch"]').attributes("disabled")).toBeDefined();
  });

  it("requires a comment to reject the whole batch", async () => {
    api.rejectWorkflowTask.mockResolvedValue(detail({ status: "rejected", can_review: false, reject_reason: "资料不全" }));
    const wrapper = mountDrawer();
    await flushPromises();

    await wrapper.get('[data-action="reject-batch"]').trigger("click");
    await flushPromises();
    expect(api.rejectWorkflowTask).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("整批驳回必须填写审批意见");

    await wrapper.get('textarea[data-field="review-comment"]').setValue("资料不全");
    await wrapper.get('[data-action="reject-batch"]').trigger("click");
    await flushPromises();
    expect(api.rejectWorkflowTask).toHaveBeenCalledWith("task-1", "资料不全");
    expect(wrapper.text()).toContain("整批驳回原因：资料不全");
    expect(wrapper.find('[data-action="reject-batch"]').exists()).toBe(false);
  });

  it("reloads when the task was handled by someone else", async () => {
    api.approveWorkflowTask.mockRejectedValue(new ApiClientError("任务已处理", 409, {
      detail: { code: "TASK_ALREADY_HANDLED", message: "任务已处理" },
    }));
    const wrapper = mountDrawer();
    await flushPromises();
    api.getWorkflowInstance.mockResolvedValue(detail({ status: "approved", can_review: false, current_task_id: null }));

    await wrapper.get('[data-action="approve-batch"]').trigger("click");
    await flushPromises();

    expect(api.getWorkflowInstance).toHaveBeenCalledTimes(2);
    expect(wrapper.emitted("updated")).toHaveLength(1);
    expect(wrapper.get('[data-field="instance-status"]').text()).toBe("全部通过");
    expect(wrapper.find('[data-action="approve-batch"]').exists()).toBe(false);
  });

  it("is read-only for viewers without review rights", async () => {
    api.getWorkflowInstance.mockResolvedValue(detail({
      can_review: false,
      items: [item("p1", "岩板餐桌", "rejected")],
    }));
    const wrapper = mountDrawer();
    await flushPromises();

    expect(wrapper.find('[data-field="item-decision"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="approve-batch"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("驳回原因：规格不符");
  });
});
