<template>
  <aside class="rail" aria-label="全局导航">
    <RouterLink to="/plans" class="rail-brand" title="回到我的方案" aria-label="回到我的方案">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M3 10.5L12 3l9 7.5" />
        <path d="M5 9.5V20h14V9.5" />
        <path d="M10 20v-6h4v6" />
      </svg>
    </RouterLink>

    <nav class="rail-nav" aria-label="主导航">
      <RouterLink
        to="/plans"
        class="rail-item"
        :class="{ on: isPlansActive }"
        title="我的方案"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="3" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="3" width="7" height="7" rx="1.5" />
          <rect x="3" y="14" width="7" height="7" rx="1.5" />
          <rect x="14" y="14" width="7" height="7" rx="1.5" />
        </svg>
        <span>方案</span>
      </RouterLink>

      <RouterLink
        to="/find"
        class="rail-item"
        :class="{ on: route.path.startsWith('/find') }"
        title="找户型"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="11" cy="11" r="7" />
          <path d="M20 20l-3.8-3.8" />
        </svg>
        <span>找户型</span>
      </RouterLink>

      <RouterLink
        to="/renders"
        class="rail-item"
        :class="{ on: route.path.startsWith('/renders') }"
        title="我的效果图"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="18" height="16" rx="2.5" />
          <circle cx="9" cy="10" r="1.5" />
          <path d="M21 16l-5-5-6 6-2.5-2.5L3 19" />
        </svg>
        <span>效果图</span>
      </RouterLink>

      <!-- 会话记录：点击在右侧弹出「最近出图会话」浮层 -->
      <div class="sessions-wrap">
        <button
          type="button"
          class="rail-item"
          :class="{ on: isStudioActive || sessionsOpen }"
          :aria-expanded="sessionsOpen"
          aria-label="出图会话"
          title="最近出图会话"
          @click.stop="toggleSessions"
        >
          <span v-if="hasActiveRenderJobs" class="pulse-dot" aria-label="有效果图正在生成中" />
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7A8.4 8.4 0 0 1 4 11.5 8.5 8.5 0 1 1 21 11.5z" />
          </svg>
          <span>会话</span>
        </button>

        <div v-if="sessionsOpen" class="sessions-popover" role="dialog" aria-label="最近出图会话" @click.stop>
          <div class="popover-head">
            <strong>最近出图会话</strong>
            <span v-if="hasActiveRenderJobs" class="live-badge">生成中</span>
          </div>

          <div v-if="sessionsLoading && !sessions.length" class="popover-empty">加载中…</div>
          <div v-else-if="!sessions.length" class="popover-empty">
            <p>还没有出图会话</p>
            <button type="button" class="popover-link" @click="goPlansFromPopover">去我的方案选户型</button>
          </div>
          <div v-else class="sessions-list">
            <button
              v-for="item in sessions"
              :key="item.planId"
              type="button"
              class="session-row"
              :class="{ active: isCurrentPlanStudio(item.planId) }"
              @click="openSession(item)"
            >
              <div class="session-main">
                <div class="session-title-line">
                  <span v-if="item.inFlight" class="row-dot" aria-hidden="true" />
                  <strong class="session-name">{{ item.planName }}</strong>
                </div>
                <span class="session-sub">
                  {{
                    item.inFlight
                      ? `正在生成 ${item.latestRoom}…`
                      : item.planExists
                        ? `${item.latestRoom} · ${item.latestStyle} · ${item.succeededCount} 张`
                        : `未保存方案 · ${item.succeededCount} 张 · 点击查看成片`
                  }}
                </span>
              </div>
              <span class="session-time">{{ formatShortTime(item.updatedAt) }}</span>
            </button>
          </div>
        </div>
      </div>
    </nav>

    <div class="account">
      <button
        type="button"
        class="who"
        :aria-expanded="open"
        aria-label="账号"
        :title="`账号：${phone}`"
        @click.stop="toggleAccount"
      >
        <Icon name="user" />
      </button>
      <div v-if="open" class="menu" role="menu">
        <div class="menu-head">
          <span class="menu-label">当前账号</span>
          <strong>{{ phone }}</strong>
        </div>
        <button type="button" role="menuitem" @click="leave">退出登录</button>
        <button type="button" role="menuitem" class="danger" @click="closing = true">注销账号</button>
      </div>
    </div>

    <Modal v-if="closing" title="注销账号" @close="closing = false">
      <p class="warn">{{ planCount === null ? "你的方案" : `你的 ${planCount} 份方案` }}会全部删除，不能恢复。</p>
      <LoginForm purpose="close" submit-label="删除方案并注销" @done="onClosed" />
    </Modal>
  </aside>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import { api } from "../api/client";
import {
  hasActiveRenderJobs,
  isJobInFlight,
  syncActiveRenderFlag,
} from "../editor/renderSessionStore";
import { showToast } from "../feedback";
import { errorText, logout, signedOut, user } from "../session";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";
import LoginForm from "./LoginForm.vue";

interface SessionItem {
  planId: string;
  planName: string;
  planExists: boolean;
  inFlight: boolean;
  latestRoom: string;
  latestStyle: string;
  succeededCount: number;
  updatedAt: string;
}

const route = useRoute();
const router = useRouter();
/** 在小程序换绑过手机号时，接口不返回号码。 */
const phone = computed(() => user.value?.phone ?? "我的账号");
const isStudioActive = computed(
  () => (route.path.startsWith("/plans/") || route.path.startsWith("/new/")) && route.query.studio === "1",
);
const isPlansActive = computed(
  () => !isStudioActive.value && (route.path.startsWith("/plans") || route.path.startsWith("/new/")),
);

const open = ref(false);
const sessionsOpen = ref(false);
const sessionsLoading = ref(false);
const sessions = ref<SessionItem[]>([]);
const closing = ref(false);
const planCount = ref<number | null>(null);

function isCurrentPlanStudio(planId: string): boolean {
  return isStudioActive.value && route.path === `/plans/${planId}`;
}

function toggleAccount() {
  sessionsOpen.value = false;
  open.value = !open.value;
}

function toggleSessions() {
  open.value = false;
  sessionsOpen.value = !sessionsOpen.value;
  if (sessionsOpen.value) {
    void loadSessions();
  }
}

async function loadAllPlanNames(): Promise<Record<string, string>> {
  const names: Record<string, string> = {};
  let page = 1;
  while (page <= 10) {
    const res = await api.listPlans(page).catch(() => null);
    if (!res) break;
    for (const p of res.items) {
      names[p.id] = p.document.name || p.floor_plan.name;
    }
    if (res.items.length === 0 || Object.keys(names).length >= res.total) break;
    page += 1;
  }
  return names;
}

async function loadSessions() {
  sessionsLoading.value = true;
  try {
    const [jobList, planNames] = await Promise.all([
      api.listRenderJobs().catch(() => null),
      loadAllPlanNames(),
    ]);
    if (!jobList) return;
    syncActiveRenderFlag(jobList);

    const byPlan = new Map<string, SessionItem>();
    for (const job of jobList) {
      if (!job.user_plan_id) continue;
      const pid = job.user_plan_id;
      const inFlight = isJobInFlight(job.status);
      const planExists = Boolean(planNames[pid]);
      const existing = byPlan.get(pid);
      if (!existing) {
        byPlan.set(pid, {
          planId: pid,
          planName: planNames[pid] || job.floor_plan_snapshot?.name || "未保存方案",
          planExists,
          inFlight,
          latestRoom: job.room_label || "空间",
          latestStyle: job.style_template?.name || "AI 效果图",
          succeededCount: job.status === "SUCCEEDED" ? 1 : 0,
          updatedAt: job.updated_at || job.created_at || "",
        });
      } else {
        if (inFlight) {
          existing.inFlight = true;
          existing.latestRoom = job.room_label || existing.latestRoom;
        }
        if (job.status === "SUCCEEDED") {
          existing.succeededCount += 1;
        }
      }
    }

    sessions.value = [...byPlan.values()].sort((a, b) => {
      if (a.inFlight !== b.inFlight) return a.inFlight ? -1 : 1;
      return b.updatedAt.localeCompare(a.updatedAt);
    });
  } finally {
    sessionsLoading.value = false;
  }
}

function openSession(item: SessionItem) {
  sessionsOpen.value = false;
  if (item.planExists) {
    void router.push({ path: `/plans/${item.planId}`, query: { studio: "1" } });
  } else {
    void router.push({ path: "/renders", query: { plan: item.planId } });
  }
}

function goPlansFromPopover() {
  sessionsOpen.value = false;
  void router.push("/plans");
}

function formatShortTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const hh = String(date.getHours()).padStart(2, "0");
  const mm = String(date.getMinutes()).padStart(2, "0");
  if (
    date.getFullYear() === now.getFullYear() &&
    date.getMonth() === now.getMonth() &&
    date.getDate() === now.getDate()
  ) {
    return `${hh}:${mm}`;
  }
  return `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

watch(closing, async (value) => {
  if (value) planCount.value = await api.listPlans().then(({ total }) => total, () => null);
});
async function leave() {
  try {
    await logout();
    await router.replace("/");
  } catch (error) {
    showToast(errorText(error), "error");
  }
}
function onClosed() {
  signedOut();
  void router.replace("/");
  showToast("账号已注销");
}
const hide = () => {
  open.value = false;
  sessionsOpen.value = false;
};
onMounted(() => {
  document.addEventListener("click", hide);
});
onBeforeUnmount(() => document.removeEventListener("click", hide));
</script>

<style scoped>
.rail {
  position: relative;
  z-index: 20;
  display: flex;
  flex: none;
  flex-direction: column;
  align-items: center;
  width: 64px;
  height: 100%;
  padding: 12px 8px;
  background: #fff;
  border-right: 1px solid var(--line, #e4ddd2);
  user-select: none;
}

.rail-brand {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: var(--brand, #b5542c);
  color: #fff;
  text-decoration: none;
  transition: background-color 0.15s;
}

.rail-brand:hover {
  background: var(--brand-deep, #9b4420);
}

.rail-brand svg {
  width: 20px;
  height: 20px;
}

.rail-nav {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  width: 100%;
  margin-top: 16px;
  margin-bottom: auto;
}

.rail-item {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  width: 48px;
  height: 48px;
  border: 0;
  border-radius: 12px;
  background: transparent;
  color: var(--ink-3, #6f675d);
  text-decoration: none;
  cursor: pointer;
  transition: background-color 0.15s, color 0.15s;
}

.rail-item svg {
  width: 19px;
  height: 19px;
}

.rail-item span {
  font-size: 10px;
  font-weight: 500;
  line-height: 1;
}

.rail-item:hover {
  background: var(--paper-2, #f5f1ea);
  color: var(--ink, #2c2620);
}

.rail-item.on {
  background: #fdf3ec;
  color: var(--accent, #b5542c);
}

.rail-item.on::before {
  content: "";
  position: absolute;
  left: -8px;
  top: 50%;
  transform: translateY(-50%);
  width: 3px;
  height: 22px;
  border-radius: 0 3px 3px 0;
  background: var(--accent, #b5542c);
}

.sessions-wrap {
  position: relative;
}

.pulse-dot {
  position: absolute;
  top: 7px;
  right: 8px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent, #b5542c);
  box-shadow: 0 0 0 2px #fff;
  animation: rail-pulse 1.4s ease-in-out infinite;
}

@keyframes rail-pulse {
  0%, 100% { transform: scale(1); opacity: 1; }
  50% { transform: scale(1.28); opacity: 0.65; }
}

.sessions-popover {
  position: absolute;
  left: 58px;
  top: 0;
  width: 288px;
  max-height: 420px;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--line, #e4ddd2);
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 16px 38px rgba(44, 38, 32, 0.18);
  z-index: 45;
  overflow: hidden;
}

.popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-bottom: 1px solid #f0eae0;
  font-size: 13px;
}

.live-badge {
  padding: 2px 8px;
  border-radius: 999px;
  background: #fdf3ec;
  color: var(--accent, #b5542c);
  font-size: 11px;
  font-weight: 600;
}

.popover-empty {
  padding: 22px 16px;
  text-align: center;
  font-size: 13px;
  color: var(--muted, #8a8177);
}

.popover-empty p {
  margin: 0 0 8px;
}

.popover-link {
  border: 0;
  background: none;
  color: var(--accent, #b5542c);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}

.sessions-list {
  overflow-y: auto;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.session-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: 0;
  border-radius: 10px;
  background: transparent;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.15s;
}

.session-row:hover {
  background: var(--paper, #faf7f2);
}

.session-row.active {
  background: #fdf3ec;
}

.session-main {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.session-title-line {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.row-dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent, #b5542c);
  animation: rail-pulse 1.4s ease-in-out infinite;
}

.session-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #2c2620);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.session-sub {
  font-size: 11px;
  color: var(--muted, #8a8177);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.session-time {
  flex: none;
  font-size: 11px;
  color: var(--muted, #8a8177);
  font-variant-numeric: tabular-nums;
}

.account {
  position: relative;
  flex: none;
}

.who {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  border: 1px solid var(--line, #e4ddd2);
  background: var(--paper-2, #f5f1ea);
  color: var(--ink-2, #4d463e);
  cursor: pointer;
  transition: background-color 0.15s;
}

.who:hover {
  background: #ebe4d8;
}

.menu {
  position: absolute;
  left: 52px;
  bottom: 0;
  width: 180px;
  padding: 6px;
  border: 1px solid var(--line, #e4ddd2);
  border-radius: 12px;
  background: #fff;
  box-shadow: 0 14px 34px rgba(44, 38, 32, 0.16);
  z-index: 40;
}

.menu-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 10px 8px;
  margin-bottom: 4px;
  border-bottom: 1px solid #f0eae0;
}

.menu-label {
  font-size: 11px;
  color: var(--muted, #8a8177);
}

.menu-head strong {
  font-size: 13px;
  color: var(--ink, #2c2620);
  font-variant-numeric: tabular-nums;
}

.menu button {
  display: block;
  width: 100%;
  height: 36px;
  padding: 0 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  font-size: 13px;
  color: var(--ink, #2c2620);
  text-align: left;
  cursor: pointer;
}

.menu button:hover {
  background: var(--paper, #faf7f2);
}

.menu .danger {
  color: var(--danger, #c23b2b);
}

.warn {
  margin-bottom: 16px;
}

@media (max-width: 767px) {
  .rail {
    order: 2;
    flex-direction: row;
    justify-content: space-around;
    width: 100%;
    height: 56px;
    padding: 0 8px;
    border-right: 0;
    border-top: 1px solid var(--line, #e4ddd2);
  }

  .rail-brand {
    display: none;
  }

  .rail-nav {
    flex-direction: row;
    justify-content: space-around;
    margin: 0;
    width: auto;
    flex: 1;
  }

  .rail-item {
    width: 56px;
    height: 44px;
  }

  .rail-item.on::before {
    display: none;
  }

  .sessions-popover {
    position: fixed;
    left: 12px;
    right: 12px;
    top: auto;
    bottom: 66px;
    width: auto;
    max-height: 55vh;
  }

  .menu {
    left: auto;
    right: 0;
    bottom: 52px;
  }
}
</style>
