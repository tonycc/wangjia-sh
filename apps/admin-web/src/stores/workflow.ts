import { defineStore } from "pinia";
import { ref } from "vue";
import { listWorkflowTasks } from "../api/workflow";
import { useIdentityStore } from "./identity";

export const REVIEW_PERMISSION = "material:product:review";
export const WORKFLOW_CONFIG_PERMISSION = "workflow:config:manage";

/** 产品审核待办计数：侧边栏徽标与审核工作台共享，审批动作完成后主动刷新，不轮询 */
export const useWorkflowStore = defineStore("workflow", () => {
  const pendingCount = ref(0);
  let pendingRequest: Promise<void> | null = null;

  function canReview(): boolean {
    const identity = useIdentityStore();
    return identity.hasPermission(REVIEW_PERMISSION) && identity.hasModule("material");
  }

  function setPendingCount(count: number) {
    pendingCount.value = Math.max(0, count);
  }

  async function refreshPendingCount(): Promise<void> {
    if (!canReview()) {
      pendingCount.value = 0;
      return;
    }
    if (!pendingRequest) {
      pendingRequest = listWorkflowTasks({ tab: "pending", page: 1, page_size: 1 })
        .then((response) => setPendingCount(response.tab_counts.pending))
        .catch(() => undefined)
        .finally(() => {
          pendingRequest = null;
        });
    }
    return pendingRequest;
  }

  function reset() {
    pendingCount.value = 0;
  }

  return { pendingCount, canReview, setPendingCount, refreshPendingCount, reset };
});
