import { defineStore } from "pinia";
import { ref } from "vue";
import { getNavigation, type NavigationEntry } from "../api/navigation";

export const useNavigationStore = defineStore("navigation", () => {
  const labels = ref<Record<string, string>>({});

  function apply(entries: NavigationEntry[]) {
    labels.value = Object.fromEntries(entries.map((entry) => [entry.key, entry.label]));
  }

  async function load(tenantId: string) {
    const response = await getNavigation(tenantId);
    apply(response.entries);
  }

  function labelFor(key: string, fallback: string) {
    return labels.value[key] || fallback;
  }

  return { labels, apply, load, labelFor };
});
