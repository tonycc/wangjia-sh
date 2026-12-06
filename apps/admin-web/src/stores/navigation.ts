import { defineStore } from "pinia";
import { ref } from "vue";
import { getNavigation, type NavigationEntry } from "../api/navigation";

export const useNavigationStore = defineStore("navigation", () => {
  const labels = ref<Record<string, string>>({});
  const groupOrder = ref<string[]>([]);

  function apply(entries: NavigationEntry[], nextGroupOrder?: string[]) {
    labels.value = Object.fromEntries(entries.map((entry) => [entry.key, entry.label]));
    const derivedOrder = nextGroupOrder && nextGroupOrder.length > 0
      ? nextGroupOrder
      : entries.filter((entry) => entry.kind === "group").map((entry) => entry.key);
    groupOrder.value = [...derivedOrder];
  }

  async function load(tenantId: string) {
    const response = await getNavigation(tenantId);
    apply(response.entries, response.group_order);
  }

  function reset() {
    labels.value = {};
    groupOrder.value = [];
  }

  function labelFor(key: string, fallback: string) {
    return labels.value[key] || fallback;
  }

  function sortGroups<T extends { key: string }>(groups: T[]): T[] {
    if (groupOrder.value.length === 0) return groups;
    const rank = new Map(groupOrder.value.map((key, index) => [key, index]));
    return groups
      .map((group, index) => ({ group, index }))
      .sort((a, b) => {
        const ra = rank.get(a.group.key);
        const rb = rank.get(b.group.key);
        if (ra !== undefined && rb !== undefined) return ra - rb;
        if (ra !== undefined) return -1;
        if (rb !== undefined) return 1;
        return a.index - b.index;
      })
      .map((item) => item.group);
  }

  return { labels, groupOrder, apply, load, reset, labelFor, sortGroups };
});
