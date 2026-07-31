import { createPinia, setActivePinia } from "pinia";
import ElementPlus from "element-plus";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import TagManagement from "./TagManagement.vue";

vi.mock("../../material/materialRepository", () => ({
  materialRepository: {
    listTagGroups: vi.fn(async () => [{
      id: "style",
      code: "style",
      name: "设计风格",
      description: null,
      sort_order: 10,
      status: "active",
      tags: [{
        id: "modern",
        group_id: "style",
        code: "modern",
        name: "现代",
        description: null,
        sort_order: 10,
        status: "active",
      }],
    }]),
  },
}));

describe("TagManagement", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("renders tag groups and their tags", async () => {
    const wrapper = mount(TagManagement, { global: { plugins: [ElementPlus] } });
    await flushPromises();

    expect(wrapper.find('[data-section="tag-group-maintenance"]').exists()).toBe(true);
    expect(wrapper.find('[data-section="tag-maintenance"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("设计风格");
    expect(wrapper.text()).toContain("现代");
  });

  it("does not ask users to enter a tag code", async () => {
    const wrapper = mount(TagManagement, {
      global: {
        plugins: [ElementPlus],
        stubs: {
          teleport: true,
          ElDialog: {
            template: "<div><slot /><slot name=\"footer\" /></div>",
          },
        },
      },
    });
    await flushPromises();

    expect(wrapper.text()).toContain("标签名称");
    expect(wrapper.text()).not.toContain("标签 Code");
    expect(wrapper.text()).not.toContain("modern");
  });
});
