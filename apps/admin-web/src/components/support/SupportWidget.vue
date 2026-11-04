<script setup lang="ts">
import { computed, ref } from "vue";
import { Service } from "@element-plus/icons-vue";
import {
  addSupportMessage,
  createSupportTicket,
  getErrorMessage,
  getMySupportTicket,
  listMySupportTickets,
  type SupportTicketDetail,
  type SupportTicketSummary,
} from "../../api/client";
import { useIdentityStore } from "../../stores/identity";
import { supportStatusLabel } from "../../views/support/labels";
import SupportThread from "./SupportThread.vue";

type Panel = "list" | "compose" | "thread";

const identity = useIdentityStore();
const open = ref(false);
const panel = ref<Panel>("list");
const tickets = ref<SupportTicketSummary[]>([]);
const active = ref<SupportTicketDetail | null>(null);
const loading = ref(false);
const sending = ref(false);
const error = ref("");
const subject = ref("");
const body = ref("");
const followUp = ref("");

const displayName = computed(
  () => identity.me?.display_name || identity.me?.email || identity.me?.phone || "用户",
);

async function loadList() {
  loading.value = true;
  error.value = "";
  try {
    tickets.value = await listMySupportTickets();
  } catch (err) {
    tickets.value = [];
    error.value = getErrorMessage(err, "问题列表加载失败");
  } finally {
    loading.value = false;
  }
}

async function toggle() {
  open.value = !open.value;
  if (open.value) {
    panel.value = "list";
    await loadList();
  }
}

async function openTicket(ticketId: string) {
  loading.value = true;
  error.value = "";
  try {
    active.value = await getMySupportTicket(ticketId);
    panel.value = "thread";
  } catch (err) {
    error.value = getErrorMessage(err, "问题加载失败");
  } finally {
    loading.value = false;
  }
}

async function submitNew() {
  const nextSubject = subject.value.trim();
  const nextBody = body.value.trim();
  if (!nextSubject || !nextBody) {
    error.value = "请填写主题和问题内容。";
    return;
  }
  sending.value = true;
  error.value = "";
  try {
    active.value = await createSupportTicket({ subject: nextSubject, body: nextBody });
    subject.value = "";
    body.value = "";
    panel.value = "thread";
    await loadList();
  } catch (err) {
    error.value = getErrorMessage(err, "提交失败");
  } finally {
    sending.value = false;
  }
}

async function sendFollowUp() {
  if (!active.value) return;
  const next = followUp.value.trim();
  if (!next) return;
  sending.value = true;
  error.value = "";
  try {
    active.value = await addSupportMessage(active.value.id, next);
    followUp.value = "";
    await loadList();
  } catch (err) {
    error.value = getErrorMessage(err, "发送失败");
  } finally {
    sending.value = false;
  }
}
</script>

<template>
  <div class="support-widget">
    <section v-if="open" class="support-panel" aria-label="客服">
      <header class="support-panel-header">
        <div>
          <div class="support-panel-title">客服</div>
          <div class="muted">{{ displayName }}</div>
        </div>
        <el-button link type="primary" @click="open = false">关闭</el-button>
      </header>

      <el-alert v-if="error" :title="error" type="error" show-icon @close="error = ''" />

      <div v-loading="loading" class="support-panel-body">
        <template v-if="panel === 'list'">
          <div class="support-panel-toolbar">
            <span class="muted">我的问题</span>
            <el-button type="primary" size="small" @click="error = ''; panel = 'compose'">新问题</el-button>
          </div>
          <p v-if="!loading && tickets.length === 0" class="muted">还没有提问，点「新问题」开始。</p>
          <button
            v-for="ticket in tickets"
            :key="ticket.id"
            type="button"
            class="support-ticket"
            @click="openTicket(ticket.id)"
          >
            <span class="support-ticket-subject">{{ ticket.subject }}</span>
            <span class="status-tag" :class="ticket.status === 'pending' ? 'pending' : ticket.status === 'replied' ? 'processing' : 'closed'">
              {{ supportStatusLabel(ticket.status) }}
            </span>
          </button>
        </template>

        <template v-else-if="panel === 'compose'">
          <el-button link type="primary" @click="panel = 'list'">返回</el-button>
          <el-input v-model="subject" maxlength="80" show-word-limit placeholder="问题主题，例如：品牌资料保存失败" />
          <el-input
            v-model="body"
            type="textarea"
            :autosize="{ minRows: 4, maxRows: 6 }"
            maxlength="2000"
            show-word-limit
            placeholder="说明发生了什么、你期望的结果"
          />
          <div class="support-panel-toolbar">
            <span></span>
            <el-button type="primary" :loading="sending" @click="submitNew">提交</el-button>
          </div>
        </template>

        <template v-else-if="active">
          <div class="support-panel-toolbar">
            <el-button link type="primary" @click="panel = 'list'">返回</el-button>
            <span class="status-tag" :class="active.status === 'pending' ? 'pending' : active.status === 'replied' ? 'processing' : 'closed'">
              {{ supportStatusLabel(active.status) }}
            </span>
          </div>
          <div class="support-ticket-subject">{{ active.subject }}</div>
          <SupportThread :messages="active.messages" />
          <p v-if="active.status === 'closed'" class="muted">这张工单已关闭。如果还有问题，请新开一张。</p>
          <div v-else class="support-follow-up">
            <el-input
              v-model="followUp"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 4 }"
              maxlength="2000"
              placeholder="继续补充"
            />
            <el-button type="primary" :loading="sending" :disabled="!followUp.trim()" @click="sendFollowUp">
              发送
            </el-button>
          </div>
        </template>
      </div>
    </section>

    <el-button
      type="primary"
      class="support-launcher"
      circle
      :aria-label="open ? '收起客服' : '客服'"
      @click="toggle"
    >
      <Service />
    </el-button>
  </div>
</template>

<style scoped>
.support-widget {
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 30;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
}

.support-panel {
  width: 360px;
  max-width: calc(100vw - 40px);
  height: 460px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: var(--spacing-card);
  background: var(--color-bg-base);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
}

.support-panel-header,
.support-panel-toolbar,
.support-follow-up {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.support-panel-title,
.support-ticket-subject {
  color: var(--color-text-heading);
  font-size: var(--font-size-title);
  font-weight: var(--font-weight-title);
}

.support-panel-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  overflow: auto;
}

.support-ticket {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-button);
  background: var(--color-bg-page);
  text-align: left;
  cursor: pointer;
}

.support-follow-up { align-items: flex-end; }

.support-launcher {
  width: 48px;
  height: 48px;
}
.support-launcher :deep(svg) {
  width: 22px;
  height: 22px;
}
</style>
