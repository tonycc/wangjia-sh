import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";
import App from "./App.vue";
import { ApiError, api } from "./api/client";
import { signedOut, status } from "./session";

// 3D 加载失败时，首页和登录照常可用。
vi.mock("./home/HomeScene.vue", () => { throw new Error("3D 不可用"); });

async function open(path: string) {
  // 与浏览器一致：地址先在，路由在挂载时才开始解析。
  const history = createMemoryHistory();
  history.replace(path);
  const router = createRouter({
    history,
    routes: [
      { path: "/", component: { render: () => null } },
      ...["/plans", "/find", "/plans/:id"].map((path) => ({ path, component: async () => ({ template: "<p class='inner'>内页</p>" }) })),
    ],
  });
  const wrapper = mount(App, { global: { plugins: [router] } });
  await flushPromises();
  return { router, wrapper };
}
async function login(wrapper: Awaited<ReturnType<typeof open>>["wrapper"]) {
  await wrapper.find("#login-phone").setValue("13800138000");
  await wrapper.find("#login-agree").setValue(true);
  await wrapper.findAll("button").find((button) => button.text() === "获取验证码")!.trigger("click");
  await flushPromises();
  await wrapper.find("#login-code").setValue("123456");
  await wrapper.find("#login-code").element.closest("form")!.dispatchEvent(new Event("submit"));
  await flushPromises();
}
function backend(total: number) {
  vi.spyOn(api, "me").mockRejectedValue(new ApiError(401, "SESSION_EXPIRED", ""));
  vi.spyOn(api, "captchaConfig").mockResolvedValue({ app_id: null });
  vi.spyOn(api, "sendCode").mockResolvedValue({ resend_after_seconds: 60, expires_in_seconds: 300 });
  vi.spyOn(api, "login").mockResolvedValue({ id: "u", phone: "138****8000" });
  vi.spyOn(api, "listPlans").mockResolvedValue({ items: [], total } as unknown as Awaited<ReturnType<typeof api.listPlans>>);
}
afterEach(() => {
  signedOut();
  vi.restoreAllMocks();
});

describe("App", () => {
  it.each([
    ["/", 0, "/find"],
    ["/", 3, "/plans"],
    ["/plans/abc", 0, "/plans/abc"],
  ])("shows only the home page until login, then opens %s with %i plans at %s", async (path, total, target) => {
    backend(total);
    const { router, wrapper } = await open(path);
    expect(wrapper.find(".inner").exists()).toBe(false);
    expect(wrapper.text()).toContain("找我家户型");
    await wrapper.findAll("button").find((button) => button.text() === "登录")!.trigger("click");
    await login(wrapper);
    expect(status.value).toBe("in");
    expect(router.currentRoute.value.path).toBe(target);
    expect(wrapper.find(".inner").exists()).toBe(true);
    wrapper.unmount();
  });

  it("stays on the inner page after a refresh", async () => {
    backend(1);
    status.value = "checking";
    vi.mocked(api.me).mockResolvedValue({ id: "u", phone: null });
    const { router, wrapper } = await open("/plans/abc");
    await flushPromises();
    expect(router.currentRoute.value.path).toBe("/plans/abc");
    wrapper.unmount();
  });
});
