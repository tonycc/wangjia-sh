import ElementPlus, { ElMessageBox } from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApprovalBatchItem, ProductItem } from "../../api/material";
import { useMaterialStore } from "../../stores/material";
import BatchDetailDrawer from "./BatchDetailDrawer.vue";

const api = vi.hoisted(() => ({
  getWorkflowInstance: vi.fn(),
  withdrawWorkflowInstance: vi.fn(),
}));
const repo = vi.hoisted(() => ({
  submitApprovalBatch: vi.fn(),
  listProducts: vi.fn(),
  listImportBatches: vi.fn(),
}));

vi.mock("../../api/workflow", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/workflow")>();
  return { ...original, ...api };
});
vi.mock("../../material/materialRepository", () => ({ materialRepository: repo }));

const batch = {
  id: "apr-1",
  batch_no: "APR-20261204-000001",
  title: "12 月新品",
  source_kind: "manual",
  import_batch_id: null,
  import_batch_no: null,
  source_party_id: "party-1",
  source_party_name: "示例供应商",
  workflow_instance_id: "wf-1",
  status: "partially_approved",
  current_node_name: null,
  current_step_order: 1,
  total_steps: 1,
  counts: { total: 2, pending: 0, approved: 1, rejected: 1, withdrawn: 0 },
  open_rejected_count: 1,
  latest_reject_reason: "规格不符",
  applicant_id: "u-1",
  applicant_name: "供应商小王",
  can_withdraw: false,
  submitted_at: "2026-12-04T02:00:00Z",
  completed_at: "2026-12-04T03:00:00Z",
} as ApprovalBatchItem;

function detail(overrides: Record<string, unknown> = {}) {
  return {
    id: "wf-1",
    title: "12 月新品",
    status: "partially_approved",
    can_review: false,
    can_withdraw: false,
    current_task_id: null,
    definition_version: 1,
    steps: [{ step_order: 1, name: "运营审核", approver_role_id: "r", approver_role_name: "运营", state: "done" }],
    tasks: [],
    actions: [],
    items: [
      {
        id: "i1",
        target_type: "material_product",
        target_id: "p1",
        item_status: "approved",
        snapshot: { name: "岩板餐桌", code: "P-001", is_delivery_standard: true, is_centralized: false, remark: "常规款" },
      },
      {
        id: "i2",
        target_type: "material_product",
        target_id: "p2",
        item_status: "rejected",
        reject_reason: "规格不符",
        snapshot: { name: "实木椅", code: "P-002", is_delivery_standard: false, is_centralized: true, remark: "需复核" },
      },
    ],
    ...overrides,
  };
}

function mountDrawer(canWrite = true) {
  return mount(BatchDetailDrawer, {
    props: { batch, canWrite },
    global: {
      plugins: [ElementPlus],
      stubs: { teleport: true, ElDrawer: { template: "<div><slot /><slot name=\"footer\" /></div>" } },
    },
  });
}

describe("BatchDetailDrawer", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    Object.values(api).forEach((mock) => mock.mockReset());
    Object.values(repo).forEach((mock) => mock.mockReset());
    api.getWorkflowInstance.mockResolvedValue(detail());
    repo.listProducts.mockResolvedValue({ products: [] });
    repo.listImportBatches.mockResolvedValue([]);
    useMaterialStore().products = [
      { id: "p1", name: "岩板餐桌", approval_status: "approved", latest_approval_batch_id: "apr-1" },
      { id: "p2", name: "实木椅", approval_status: "rejected", latest_approval_batch_id: "apr-1" },
    ] as unknown as ProductItem[];
  });

  it("lets the applicant edit and resubmit rejected products of this batch", async () => {
    repo.submitApprovalBatch.mockResolvedValue({ id: "apr-2", batch_no: "APR-20261204-000002" });
    const wrapper = mountDrawer();
    await flushPromises();

    expect(wrapper.find(".data-table").exists()).toBe(true);
    const tableBody = wrapper.get(".el-table__body");
    expect(tableBody.text()).toContain("驳回原因：规格不符");
    expect(tableBody.text()).toContain("常规款");
    expect(tableBody.findAll('[data-action="edit-rejected"]')).toHaveLength(1);
    await tableBody.get('[data-action="edit-rejected"]').trigger("click");
    expect(wrapper.emitted("edit-product")?.[0]?.[0]).toMatchObject({ id: "p2" });

    const resubmit = wrapper.get('[data-action="resubmit-selected"]');
    expect(resubmit.attributes("disabled")).toBeDefined();
    await tableBody.get('[data-field="batch-item-checkbox"] input[type="checkbox"]').setValue(true);
    await resubmit.trigger("click");
    await flushPromises();

    expect(repo.submitApprovalBatch).toHaveBeenCalledWith({ product_ids: ["p2"] });
    expect(wrapper.emitted("changed")).toHaveLength(1);
  });

  it("hides rectification for read-only viewers", async () => {
    const wrapper = mountDrawer(false);
    await flushPromises();
    expect(wrapper.find('[data-action="edit-rejected"]').exists()).toBe(false);
    expect(wrapper.find('[data-action="resubmit-selected"]').exists()).toBe(false);
  });

  it("withdraws a pending batch after confirmation", async () => {
    vi.spyOn(ElMessageBox, "confirm").mockResolvedValue("confirm" as never);
    api.getWorkflowInstance.mockResolvedValue(detail({ status: "pending", can_withdraw: true }));
    api.withdrawWorkflowInstance.mockResolvedValue(detail({ status: "withdrawn", can_withdraw: false }));
    const wrapper = mountDrawer();
    await flushPromises();

    await wrapper.get('[data-action="withdraw-batch"]').trigger("click");
    await flushPromises();
    expect(api.withdrawWorkflowInstance).toHaveBeenCalledWith("wf-1");
    expect(wrapper.get('[data-field="batch-status"]').text()).toBe("已撤回");
    expect(wrapper.emitted("changed")).toHaveLength(1);
  });
});
