import { mount } from "@vue/test-utils";
import { expect, it, vi } from "vitest";
import { h } from "vue";
import { PlanScene3D } from "./planScene3dLoader";

vi.mock("./PlanScene3D.vue", () => {
  throw new Error("Failed to fetch dynamically imported module");
});

it("3D 文件下载失败时提示先保存再刷新", async () => {
  const logged = vi.spyOn(console, "error").mockImplementation(() => {});
  const warned = vi.spyOn(console, "warn").mockImplementation(() => {});
  const wrapper = mount({ render: () => h("div", [h(PlanScene3D)]) });
  await vi.waitFor(() => expect(wrapper.find('[role="alert"]').exists()).toBe(true));
  expect(wrapper.text()).toBe("3D 视图加载失败，请先保存布局，再刷新页面。");
  logged.mockRestore();
  warned.mockRestore();
  wrapper.unmount();
});
