import { mount } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import RoleSelect from "./RoleSelect.vue";

const { route, push } = vi.hoisted(() => ({
  route: { query: {} as Record<string, string> },
  push: vi.fn(),
}));

vi.mock("vue-router", () => ({
  useRoute: () => route,
  useRouter: () => ({ push }),
}));

describe("RoleSelect", () => {
  it("opens the login page for the chosen role", async () => {
    route.query = {};
    const wrapper = mount(RoleSelect);

    expect(wrapper.text()).toContain("请选择登录角色");
    expect(wrapper.text()).not.toContain("平台管理员");
    expect(wrapper.text()).toContain("企业管理员");
    expect(wrapper.text()).toContain("项目运营");
    expect(wrapper.text()).toContain("供应商");

    const projectOps = wrapper.findAll("button").find((button) => button.text().includes("项目运营"));
    await projectOps!.trigger("click");

    expect(push).toHaveBeenCalledWith("/login/project-ops");
  });

  it("keeps a redirect only when it matches the selected entry", async () => {
    route.query = { redirect: "/supply/projects" };
    const wrapper = mount(RoleSelect);
    const supplier = wrapper.findAll("button").find((button) => button.text().includes("供应商"));
    const companyAdmin = wrapper.findAll("button").find((button) => button.text().includes("企业管理员"));

    await supplier!.trigger("click");
    expect(push).toHaveBeenCalledWith({
      path: "/login/brand-party",
      query: { redirect: "/supply/projects" },
    });

    route.query = { redirect: "/platform" };
    await companyAdmin!.trigger("click");
    expect(push).toHaveBeenCalledWith("/login/tenant-admin");
  });
});
