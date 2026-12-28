<template>
  <div class="proto-bar">
    <span class="badge">原型</span>
    <span class="code">验证码 {{ DEMO_CODE }}</span>
    <label>
      <span class="wide-only">场景</span>
      <select id="proto-scenario" :value="scenario" @change="pick(($event.target as HTMLSelectElement).value as Scenario)">
        <option v-for="[value, label] in SCENARIOS" :key="value" :value="value">{{ label }}</option>
      </select>
    </label>
    <span class="grow" />
    <button class="wide-only" :aria-pressed="phone" @click="$emit('toggle')">{{ phone ? "电脑" : "手机" }}</button>
    <button @click="reset(false)">新用户</button>
    <button @click="reset(true)">重置</button>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { DEMO_CODE, getScenario, resetAll, setScenario, type Scenario } from "./server";

defineProps<{ phone: boolean }>();
defineEmits<{ toggle: [] }>();
const SCENARIOS: [Scenario, string][] = [
  ["normal", "正常"],
  ["render_quota_empty", "出图：今日 5 次已用完"],
  ["render_fail", "出图：失败并自动退额"],
  ["render_timeout", "出图：超时并自动退额"],
  ["render_blank", "出图：空白底图拦截"],
  ["search_limit", "搜索太频繁"],
  ["import_limit", "新户型达到上限"],
  ["busy", "户型服务繁忙"],
  ["session", "登录过期（下次请求）"],
  ["conflict", "保存冲突（下次保存）"],
  ["save_fail", "保存失败（下次保存）"],
];
const scenario = ref(getScenario());
function pick(value: Scenario) {
  setScenario(value);
  scenario.value = value;
}
function reset(withPlans: boolean) {
  resetAll(withPlans);
  location.hash = "/plans";
  location.reload();
}
// 一次性场景触发后会恢复正常。
let timer = 0;
onMounted(() => { timer = window.setInterval(() => { scenario.value = getScenario(); }, 500); });
onBeforeUnmount(() => clearInterval(timer));
</script>

<style scoped>
.proto-bar { display: flex; flex: none; align-items: center; gap: 12px; height: 38px; padding: 0 14px; background: #1c1815; color: #d9d0c4; font-size: 12px; }
.badge { flex: none; white-space: nowrap; padding: 1px 8px; border-radius: 9px; background: #d9d0c4; color: #1c1815; font-weight: 650; }
.grow { flex: 1; }
.code { white-space: nowrap; }
label { display: flex; align-items: center; gap: 6px; }
select, button { height: 26px; padding: 0 9px; border: 1px solid #4a433b; border-radius: 6px; background: #2c2620; color: #fff; white-space: nowrap; }
button:hover { background: #3d342b; }
@media (max-width: 767px) {
  .proto-bar { gap: 7px; padding: 0 8px; }
  .wide-only { display: none; }
  select { width: 100%; max-width: 104px; }
}
</style>
