<script setup lang="ts">
import { computed } from "vue";
import {
  ACTION_LABELS,
  formatDateTime,
  type WorkflowInstanceDetail,
} from "../../api/workflow";

const props = defineProps<{ detail: WorkflowInstanceDetail }>();

type StepStatus = "wait" | "process" | "finish" | "error" | "success";

const activeIndex = computed(() => {
  const index = props.detail.steps.findIndex((step) => step.state === "current");
  return index >= 0 ? index : props.detail.steps.length;
});

function stepStatus(state: string): StepStatus {
  if (state === "done") return "success";
  if (state === "current") {
    return props.detail.status === "rejected" ? "error" : props.detail.status === "pending" ? "process" : "finish";
  }
  return "wait";
}

const timelineTone: Record<string, "primary" | "success" | "warning" | "danger" | "info"> = {
  submit: "primary",
  resubmit: "primary",
  auto_approve: "success",
  approve: "success",
  reject: "danger",
  withdraw: "info",
  reassign: "warning",
};
</script>

<template>
  <div class="workflow-progress">
    <el-steps
      :active="activeIndex"
      align-center
      class="workflow-steps"
      data-field="workflow-steps"
    >
      <el-step
        v-for="step in detail.steps"
        :key="step.step_order"
        :title="step.name"
        :description="step.approver_role_name || ''"
        :status="stepStatus(step.state)"
      />
    </el-steps>

    <el-alert
      v-if="detail.status === 'rejected' && detail.reject_reason"
      type="error"
      show-icon
      :closable="false"
      :title="`整批驳回原因：${detail.reject_reason}`"
    />

    <slot />

    <div class="workflow-timeline-block">
      <div class="workflow-block-title">审批时间轴</div>
      <el-timeline class="workflow-timeline">
        <el-timeline-item
          v-for="action in detail.actions"
          :key="action.id"
          :type="timelineTone[action.action] ?? 'info'"
          :timestamp="formatDateTime(action.created_at)"
        >
          <div class="timeline-title">
            {{ ACTION_LABELS[action.action] ?? action.action }} · {{ action.actor_name }}
            <span v-if="action.actor_role" class="timeline-role">（{{ action.actor_role }}）</span>
          </div>
          <div v-if="action.comment" class="timeline-comment">{{ action.comment }}</div>
        </el-timeline-item>
      </el-timeline>
    </div>
  </div>
</template>

<style scoped>
.workflow-progress {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-section);
}
.workflow-steps {
  padding: 12px 0;
  background: var(--color-bg-subtle);
  border-radius: var(--radius-card);
}
.workflow-block-title {
  margin-bottom: 10px;
  font-size: var(--font-size-body);
  font-weight: 600;
  color: var(--color-text-heading);
}
.workflow-timeline {
  padding-left: 4px;
}
.timeline-title {
  font-size: var(--font-size-body);
  color: var(--color-text-primary);
}
.timeline-role {
  color: var(--color-text-secondary);
}
.timeline-comment {
  margin-top: 4px;
  font-size: var(--font-size-caption);
  color: var(--color-text-secondary);
  white-space: pre-wrap;
}
</style>
