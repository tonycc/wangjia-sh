import { mount, flushPromises } from "@vue/test-utils";
import ElementPlus from "element-plus";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectQuantityInfo from "./ProjectQuantityInfo.vue";

const mocks = vi.hoisted(() => ({
  sheets: vi.fn(), records: vi.fn(), push: vi.fn(), permissions: ["quantity:read"],
}));
vi.mock("vue-router", () => ({ useRouter: () => ({ push: mocks.push }) }));
vi.mock("../../stores/identity", () => ({ useIdentityStore: () => ({
  hasPermission: (permission: string) => mocks.permissions.includes(permission),
}) }));
vi.mock("../../quantity/quantityRepository", () => ({ quantityRepository: { listSheets: mocks.sheets } }));
vi.mock("../../quantity/syncRecordRepository", () => ({ syncRecordRepository: { listSyncRecords: mocks.records } }));
const sheet = (code: string) => ({ id: code, project_code: code, name: `算量-${code}`,
  latest_operation_version_no: 1, latest_operation_status: "draft", total_amount: "123.45",
  matched_part_count: 1, part_count: 2 });
const record = (code: string) => ({ id: `sync-${code}`, project_code: code,
  sheet_id: null, status: "failed", payload: { design_name: `同步-${code}` }, error_message: "模型数据错误" });
const render = () => mount(ProjectQuantityInfo, { props: { projectCode: "P1", projectId: "project-1" }, global: { plugins: [ElementPlus] } });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.permissions = ["quantity:read"];
  mocks.sheets.mockResolvedValue({ items: [sheet("P1"), sheet("P10")] });
  mocks.records.mockResolvedValue({ items: [record("P1"), record("P10")] });
});

describe("项目算量信息", () => {
  it("精确匹配项目编号，包含无算量单的失败记录，并支持详情跳转", async () => {
    const wrapper = render();
    await flushPromises();
    expect(mocks.sheets).toHaveBeenCalledWith({ keyword: "P1" });
    expect(mocks.records).toHaveBeenCalledWith({ keyword: "P1" });
    expect(wrapper.text()).toContain("算量-P1");
    expect(wrapper.text()).toContain("同步-P1");
    expect(wrapper.text()).not.toContain("P10");
    expect(wrapper.text()).toContain("模型数据错误");
    expect(wrapper.text()).not.toContain("方案总价");
    expect(wrapper.text()).not.toContain("123.45");
    await wrapper.get('[data-action="project-sync-detail"]').trigger("click");
    expect(mocks.push).toHaveBeenCalledWith({ path: "/supply/quantities/sync-records/sync-P1", query: { from: "project", projectId: "project-1" } });
    await wrapper.get('[data-action="project-sheet-detail"]').trigger("click");
    expect(mocks.push).toHaveBeenCalledWith({ path: "/supply/quantities/P1", query: { from: "project", projectId: "project-1" } });
    wrapper.unmount();
  });

  it("没有算量读取权限时不请求、不展示数据", async () => {
    mocks.permissions = [];
    const wrapper = render();
    await flushPromises();
    expect(mocks.sheets).not.toHaveBeenCalled();
    expect(mocks.records).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("项目产品库");
    expect(wrapper.find('[data-section="project-quantity-sheets"]').exists()).toBe(false);
    wrapper.unmount();
  });

  it("价格权限控制且单个区块失败不影响另一区块，允许重试", async () => {
    mocks.permissions.push("quantity:price:read");
    mocks.records.mockRejectedValueOnce(new Error("failed"));
    const wrapper = render();
    await flushPromises();
    expect(wrapper.text()).toContain("加载项目算量同步记录失败");
    expect(wrapper.text()).toContain("算量-P1");
    expect(wrapper.text()).toContain("123.45");
    await wrapper.findAll("button").find((button) => button.text() === "重新加载")!.trigger("click");
    await flushPromises();
    expect(wrapper.text()).not.toContain("加载项目算量同步记录失败");
    expect(wrapper.text()).toContain("同步-P1");
    wrapper.unmount();
  });

  it("切换项目后忽略旧项目晚到的响应", async () => {
    let resolveOld!: (value: { items: ReturnType<typeof sheet>[] }) => void;
    mocks.sheets.mockReturnValueOnce(new Promise((resolve) => { resolveOld = resolve; }));
    const wrapper = render();
    await flushPromises();
    mocks.sheets.mockResolvedValueOnce({ items: [sheet("P2")] });
    mocks.records.mockResolvedValueOnce({ items: [] });
    await wrapper.setProps({ projectCode: "P2" });
    await flushPromises();
    resolveOld({ items: [sheet("P1")] });
    await flushPromises();
    expect(wrapper.text()).toContain("算量-P2");
    expect(wrapper.text()).not.toContain("算量-P1");
    expect(wrapper.text()).toContain("暂无该项目的算量同步记录");
    wrapper.unmount();
  });
});
