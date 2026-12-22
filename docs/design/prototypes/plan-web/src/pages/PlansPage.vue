<template>
  <div class="page">
    <div class="title">
      <h1>我的方案</h1>
      <button v-if="plans?.length" class="btn primary" @click="go('/find')"><Icon name="plus" :size="18" />新方案</button>
    </div>
    <p v-if="error" class="failed">{{ error }} <button class="link" @click="load">重试</button></p>
    <div v-else-if="!plans" class="grid"><div v-for="n in 3" :key="n" class="card ghost" /></div>
    <div v-else-if="!plans.length" class="empty">
      <button class="btn primary" @click="go('/find')">找到我家户型</button>
    </div>
    <div v-else class="grid">
      <article v-for="plan in plans" :key="plan.id" class="card">
        <a :href="`#/edit/${plan.id}`" class="cover" @click.prevent="go(`/edit/${plan.id}`)"><PlanFigure :document="plan.document" :label="plan.name" /></a>
        <div class="info">
          <div>
            <h3>{{ plan.name }}</h3>
            <p>{{ unit(plan.planId) }}</p>
          </div>
          <div class="more">
            <button class="icon-btn" aria-label="更多" @click.stop="menu = menu === plan.id ? '' : plan.id"><Icon name="more" /></button>
            <div v-if="menu === plan.id" class="menu" role="menu">
              <button role="menuitem" @click="startRename(plan)">重命名</button>
              <button role="menuitem" @click="duplicate(plan)">复制</button>
              <button role="menuitem" class="danger" @click="remove(plan)">删除</button>
            </div>
          </div>
        </div>
        <time>{{ timeText(plan.updatedAt) }}</time>
      </article>
    </div>
    <Modal v-if="renaming" title="重命名" @close="renaming = null">
      <form class="rename" @submit.prevent="rename">
        <div class="field"><input id="plan-name" v-model="newName" maxlength="30" aria-label="方案名称" /></div>
        <button class="btn primary wide" :disabled="!newName.trim()">确定</button>
      </form>
    </Modal>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef } from "vue";
import { ask, errorText, go, showToast, signedIn, timeText, withSession } from "../app";
import { newId } from "../id";
import { deletePlan, floorPlan, listPlans, savePlan, type SavedPlan } from "../server";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";
import PlanFigure from "../ui/PlanFigure.vue";

const plans = shallowRef<SavedPlan[] | null>(null);
const error = ref("");
const menu = ref("");
const renaming = shallowRef<SavedPlan | null>(null);
const newName = ref("");

const unit = (planId: string) => {
  const plan = floorPlan(planId);
  return plan ? `${plan.community} · ${plan.layout} · ${plan.area}㎡` : "";
};
async function load() {
  error.value = "";
  try {
    const found = await withSession(listPlans);
    if (found) plans.value = found;
    else signedIn.value = false;
  } catch (reason) {
    error.value = errorText(reason);
  }
}
async function run(action: () => Promise<unknown>, done: string) {
  try {
    if ((await withSession(action)) === null) {
      signedIn.value = false;
      return;
    }
    showToast(done);
  } catch (reason) {
    showToast(errorText(reason), "error");
  }
  await load();
}
function startRename(plan: SavedPlan) {
  renaming.value = plan;
  newName.value = plan.name;
}
function rename() {
  const plan = renaming.value;
  if (!plan) return;
  renaming.value = null;
  void run(() => savePlan(plan.id, { ...plan.document, name: newName.value.trim() }, plan.version), "已重命名");
}
const duplicate = (plan: SavedPlan) => run(() => savePlan(newId(), { ...plan.document, name: `${plan.name} 副本` }, null), "已复制");
async function remove(plan: SavedPlan) {
  if (await ask(`删除「${plan.name}」？`, "删除后不能恢复。", [{ value: "delete", label: "删除", tone: "danger" }])) await run(() => deletePlan(plan.id).then(() => true), "已删除");
}
const hide = () => { menu.value = ""; };
onMounted(() => {
  document.addEventListener("click", hide);
  void load();
});
onBeforeUnmount(() => document.removeEventListener("click", hide));
</script>

<style scoped>
.page { width: 100%; max-width: 1240px; margin: 0 auto; padding: 36px clamp(16px, 4vw, 40px) 60px; }
.title { display: flex; align-items: center; justify-content: space-between; min-height: 42px; margin-bottom: 26px; }
h1 { font-size: 28px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 32px 24px; }
.cover { display: block; padding: 20px; border-radius: 14px; background: var(--paper); transition: background-color 0.15s; }
.cover:hover { background: #f3e7d8; }
.cover svg { width: 100%; height: 210px; }
.info { display: flex; justify-content: space-between; gap: 8px; margin-top: 12px; }
.info h3 { overflow: hidden; font-size: 17px; text-overflow: ellipsis; white-space: nowrap; }
.info p, time { color: var(--muted); font-size: 14px; }
.more { position: relative; flex: none; }
.menu { position: absolute; right: 0; top: 40px; z-index: 5; width: 124px; padding: 6px; border: 1px solid var(--line); border-radius: 12px; background: #fff; box-shadow: 0 14px 34px rgba(44, 38, 32, 0.16); }
.menu button { display: block; width: 100%; height: 40px; padding: 0 12px; border-radius: 8px; text-align: left; }
.menu button:hover { background: var(--paper); }
.menu .danger { color: var(--danger); }
.ghost { height: 250px; border-radius: 14px; background: var(--paper); animation: pulse 1.2s ease-in-out infinite alternate; }
.empty { display: grid; place-items: center; min-height: 46vh; border-radius: 14px; background: var(--paper); }
.rename { display: grid; gap: 14px; }
@keyframes pulse { to { opacity: 0.5; } }
@media (max-width: 767px) {
  .page { padding-top: 22px; }
  .title { margin-bottom: 16px; }
  h1 { font-size: 23px; }
}
</style>
