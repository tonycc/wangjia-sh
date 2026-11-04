<script setup lang="ts">
import type { SupportMessage } from "../../api/client";
import { formatSupportTime } from "../../views/support/labels";

defineProps<{ messages: SupportMessage[] }>();
</script>

<template>
  <ol class="support-thread">
    <li
      v-for="message in messages"
      :key="message.id"
      class="support-message"
      :class="message.author_kind"
    >
      <div class="support-message-meta">
        {{ message.author_display_name }} · {{ formatSupportTime(message.created_at) }}
      </div>
      <p class="support-message-body">{{ message.body }}</p>
    </li>
  </ol>
</template>

<style scoped>
.support-thread {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.support-message {
  max-width: 92%;
  padding: 8px 10px;
  border-radius: var(--radius-button);
  background: var(--color-bg-subtle);
}

.support-message.staff {
  align-self: flex-end;
  background: var(--color-primary-light);
}

.support-message-meta {
  color: var(--color-text-muted);
  font-size: var(--font-size-caption);
}

.support-message-body {
  margin: 4px 0 0;
  white-space: pre-wrap;
  color: var(--color-text-primary);
  font-size: var(--font-size-body);
}
</style>
