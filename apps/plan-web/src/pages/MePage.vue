<template>
  <div class="me-page">
    <div class="me-shell">
      <section class="profile-card">
        <div class="profile-main">
          <div class="avatar" aria-hidden="true">
            <Icon name="user" />
          </div>
          <div class="profile-meta">
            <h1>{{ phone }}</h1>
            <span v-if="quota" class="quota-tag">
              今日 AI 额度剩余 {{ quota.remaining }}/{{ quota.daily_limit }} 次
            </span>
          </div>
        </div>
        <button type="button" class="btn sm" :disabled="leaving" @click="leave">
          {{ leaving ? "退出中…" : "退出登录" }}
        </button>
      </section>

      <section class="stats-grid" aria-label="我的数据">
        <div class="stat-card">
          <span class="stat-label">今日 AI 出图额度</span>
          <strong class="stat-value">
            {{ quota ? `${quota.remaining} / ${quota.daily_limit}` : "—" }}
          </strong>
          <div class="quota-bar" aria-hidden="true">
            <div class="quota-fill" :style="{ width: `${quotaPercent}%` }" />
          </div>
        </div>

        <RouterLink to="/plans" class="stat-card interactive">
          <span class="stat-label">我的方案</span>
          <strong class="stat-value">{{ planTotal === null ? "—" : planTotal }}</strong>
          <span class="stat-action">查看全部 ›</span>
        </RouterLink>

        <RouterLink to="/renders" class="stat-card interactive">
          <span class="stat-label">我的效果图</span>
          <strong class="stat-value">{{ renderCount === null ? "—" : renderCount }}</strong>
          <span class="stat-action">查看画廊 ›</span>
        </RouterLink>
      </section>

      <section class="actions-card" aria-label="快捷入口">
        <RouterLink to="/find" class="action-row">
          <span>找新户型</span>
          <span class="arrow">›</span>
        </RouterLink>
        <button type="button" class="action-row" @click="consultOpen = true">
          <span>预约设计师</span>
          <span class="arrow">›</span>
        </button>
      </section>
    </div>

    <ConsultModal
      v-if="consultOpen"
      @close="consultOpen = false"
      @submitted="showToast('预约已收到，设计师将尽快联系您')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink, useRouter } from "vue-router";
import { api, type QuotaSummary } from "../api/client";
import ConsultModal from "../editor/ConsultModal.vue";
import { showToast } from "../feedback";
import { errorText, logout, user, withSession } from "../session";
import Icon from "../ui/Icon.vue";

const router = useRouter();
const phone = computed(() => user.value?.phone ?? "我的账号");

const quota = ref<QuotaSummary | null>(null);
const planTotal = ref<number | null>(null);
const renderCount = ref<number | null>(null);
const leaving = ref(false);
const consultOpen = ref(false);

const quotaPercent = computed(() => {
  if (!quota.value || quota.value.daily_limit <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((quota.value.remaining / quota.value.daily_limit) * 100)));
});

async function leave() {
  if (leaving.value) return;
  leaving.value = true;
  try {
    await logout();
    await router.replace("/");
  } catch (error) {
    showToast(errorText(error), "error");
  } finally {
    leaving.value = false;
  }
}

onMounted(async () => {
  const [nextQuota, plansPage, jobs] = await Promise.all([
    withSession(() => api.getQuota()).catch(() => null),
    withSession(() => api.listPlans(1)).catch(() => null),
    withSession(() => api.listRenderJobs()).catch(() => null),
  ]);
  if (nextQuota) quota.value = nextQuota;
  if (plansPage) planTotal.value = plansPage.total;
  if (jobs) {
    renderCount.value = jobs.filter((j) => j.status === "SUCCEEDED" && j.result_image_url).length;
  }
});
</script>

<style scoped>
.me-page {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 28px clamp(16px, 4vw, 40px);
  background: var(--paper, #faf7f2);
}

.me-shell {
  max-width: 820px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.profile-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px;
  padding: 22px 24px;
  border-radius: 16px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.profile-main {
  display: flex;
  align-items: center;
  gap: 16px;
  min-width: 0;
}

.avatar {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: #fdf3ec;
  border: 1px solid #eccdb8;
  color: var(--accent, #b5542c);
}

.avatar :deep(svg) {
  width: 26px;
  height: 26px;
}

.profile-meta {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.profile-meta h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: var(--ink, #2c2620);
  font-variant-numeric: tabular-nums;
}

.quota-tag {
  display: inline-flex;
  align-self: flex-start;
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--paper-2, #f5f1ea);
  color: var(--ink-2, #4d463e);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.stat-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px 20px;
  border-radius: 16px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  color: inherit;
  text-decoration: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.stat-card.interactive:hover {
  border-color: #d5c9b8;
  box-shadow: 0 6px 20px rgba(44, 38, 32, 0.06);
}

.stat-label {
  font-size: 13px;
  color: var(--muted, #8a8177);
}

.stat-value {
  font-size: 26px;
  font-weight: 650;
  line-height: 1.1;
  color: var(--ink, #2c2620);
  font-variant-numeric: tabular-nums;
}

.stat-action {
  margin-top: auto;
  font-size: 12px;
  font-weight: 500;
  color: var(--accent, #b5542c);
}

.quota-bar {
  height: 6px;
  margin-top: auto;
  border-radius: 999px;
  background: var(--paper-2, #f5f1ea);
  overflow: hidden;
}

.quota-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--accent, #b5542c);
  transition: width 0.25s ease;
}

.actions-card {
  display: flex;
  flex-direction: column;
  border-radius: 16px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  overflow: hidden;
}

.action-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  height: 54px;
  padding: 0 20px;
  border: 0;
  border-bottom: 1px solid #f2ece2;
  background: transparent;
  color: var(--ink, #2c2620);
  font-size: 14px;
  font-weight: 500;
  text-decoration: none;
  cursor: pointer;
  transition: background-color 0.15s;
}

.action-row:last-child {
  border-bottom: 0;
}

.action-row:hover {
  background: var(--paper, #faf7f2);
}

.arrow {
  font-size: 18px;
  color: var(--muted, #8a8177);
}

.btn.sm {
  height: 34px;
  padding: 0 14px;
  border-radius: 8px;
  font-size: 13px;
}

@media (max-width: 720px) {
  .stats-grid {
    grid-template-columns: 1fr;
  }
}
</style>
