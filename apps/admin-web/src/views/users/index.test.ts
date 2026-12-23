import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import UserList from "./index.vue";

const { searchAdminUsers } = vi.hoisted(() => ({ searchAdminUsers: vi.fn() }));

vi.mock("vue-router", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  searchAdminUsers,
}));

function user(id: string, openid: string | null) {
  return { id, openid, phone: "138****8000", created_at: "2026-12-20T00:00:00Z", updated_at: "2026-12-20T00:00:00Z" };
}

function page(items: ReturnType<typeof user>[], total = items.length) {
  return { items, total, page: 1, page_size: 20 };
}

describe("用户列表", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    searchAdminUsers.mockReset().mockResolvedValue(page([user("u1", "openid-1"), user("u2", null)], 45));
  });
  afterEach(() => { vi.useRealTimers(); });

  function open() {
    return mount(UserList, { global: { plugins: [ElementPlus] } });
  }

  it("分页由服务端完成，没有 openid 的用户显示为网站用户", async () => {
    const wrapper = open();
    await flushPromises();
    expect(searchAdminUsers.mock.calls).toEqual([[{ keyword: "", page: 1, page_size: 20 }]]);
    expect(wrapper.text()).toContain("共 45 条");
    expect(wrapper.text()).toContain("openid-1");
    expect(wrapper.text()).toContain("网站用户");

    wrapper.findComponent({ name: "ElPagination" }).vm.$emit("update:current-page", 3);
    await flushPromises();
    expect(searchAdminUsers).toHaveBeenLastCalledWith({ keyword: "", page: 3, page_size: 20 });
    wrapper.unmount();
  });

  it("停止输入后只搜索一次，并回到第一页", async () => {
    const wrapper = open();
    await flushPromises();
    wrapper.findComponent({ name: "ElPagination" }).vm.$emit("update:current-page", 3);
    await flushPromises();
    searchAdminUsers.mockClear();
    const input = wrapper.find("input");
    for (const text of ["1", "13", "138 "]) await input.setValue(text);
    vi.advanceTimersByTime(300);
    await flushPromises();
    expect(searchAdminUsers.mock.calls).toEqual([[{ keyword: "138", page: 1, page_size: 20 }]]);
    wrapper.unmount();
  });

  it("较早的请求后返回时不覆盖新结果，失败时提示", async () => {
    let finishFirst!: (value: ReturnType<typeof page>) => void;
    searchAdminUsers.mockReturnValueOnce(new Promise((resolve) => { finishFirst = resolve; }));
    const wrapper = open();
    searchAdminUsers.mockResolvedValueOnce(page([user("u9", "newest")]));
    await wrapper.find("input").setValue("newest");
    vi.advanceTimersByTime(300);
    await flushPromises();
    finishFirst(page([user("u1", "stale")]));
    await flushPromises();
    expect(wrapper.text()).toContain("newest");
    expect(wrapper.text()).not.toContain("stale");

    searchAdminUsers.mockRejectedValueOnce(new Error("网络异常"));
    await wrapper.find("input").setValue("");
    vi.advanceTimersByTime(300);
    await flushPromises();
    expect(wrapper.text()).toContain("网络异常");
    wrapper.unmount();
  });
});
