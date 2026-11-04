<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { SupportTicketDetail } from "../../api/client";
import { latestUserMessage, roleLabel } from "../../views/support/labels";

const props = defineProps<{
  modelValue: boolean;
  ticket: SupportTicketDetail | null;
  sending: boolean;
  error: string;
}>();

const emit = defineEmits<{
  "update:modelValue": [open: boolean];
  submit: [body: string];
}>();

const body = ref("");
const latest = computed(() => (props.ticket ? latestUserMessage(props.ticket.messages) : ""));

watch(
  () => props.modelValue,
  (open) => {
    if (open) body.value = "";
  },
);

function close() {
  emit("update:modelValue", false);
}

function submit() {
  const next = body.value.trim();
  if (!next) return;
  emit("submit", next);
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="ticket ? `回复 ${ticket.submitter_display_name}` : '回复'"
    width="480px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="form-error" />
    <el-form v-if="ticket" label-position="top">
      <p class="muted">
        {{ ticket.subject }} · {{ roleLabel(ticket.roles) }}
      </p>
      <p v-if="latest" class="muted latest-message">用户最新一条：{{ latest }}</p>
      <el-form-item label="回复内容" required>
        <el-input
          v-model="body"
          type="textarea"
          :autosize="{ minRows: 4, maxRows: 8 }"
          maxlength="2000"
          show-word-limit
          placeholder="写下回复"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="close">取消</el-button>
      <el-button type="primary" :loading="sending" :disabled="!body.trim()" @click="submit">
        发送
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.form-error { margin-bottom: 12px; }
.latest-message { margin: 8px 0 12px; }
</style>
