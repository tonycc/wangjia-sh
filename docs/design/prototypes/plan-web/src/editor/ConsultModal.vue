<template>
  <Modal title="预约设计师深化方案" :width="440" @close="$emit('close')">
    <div v-if="submitted" class="done">
      <div class="done-badge"><Icon name="check" :size="26" /></div>
      <h3>预约已提交</h3>
      <p>设计师将带着您的「{{ planName }}」方案与效果图联系您。</p>
      <button class="btn primary wide" @click="$emit('close')">回到效果图</button>
    </div>

    <form v-else class="form" @submit.prevent="submit">
      <div class="context-card">
        <img v-if="renderJob?.resultImageUrl" :src="renderJob.resultImageUrl" class="thumb" alt="关联效果图" />
        <div class="meta">
          <strong>{{ planName }}</strong>
          <span>{{ renderJob ? `${renderJob.focalLabel} · ${renderJob.styleName}` : "携带当前户型布局方案" }}</span>
        </div>
      </div>

      <label class="row">
        <span>称呼</span>
        <div class="field"><input v-model="contactName" maxlength="20" placeholder="例如：陈先生 / 林女士" /></div>
      </label>
      <label class="row">
        <span>手机号</span>
        <div class="field"><input v-model="phone" type="tel" maxlength="11" placeholder="11 位手机号" /></div>
      </label>
      <label class="row">
        <span>所在城市</span>
        <div class="field"><input v-model="city" maxlength="20" placeholder="例如：深圳" /></div>
      </label>
      <label class="row">
        <span>需求备注（选填）</span>
        <div class="field"><input v-model="note" maxlength="120" placeholder="如预计装修时间、预算范围等" /></div>
      </label>

      <p class="error">{{ error }}</p>
      <button class="btn primary wide" type="submit" :disabled="submitting">
        {{ submitting ? "提交中…" : "确认预约" }}
      </button>
    </form>
  </Modal>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { rawPhone, submitConsultLead, type RenderJobRecord } from "../server";
import { errorText } from "../app";
import Icon from "../ui/Icon.vue";
import Modal from "../ui/Modal.vue";

const props = defineProps<{
  planId: string;
  planName: string;
  cityDefault?: string;
  renderJob: RenderJobRecord | null;
}>();
const emit = defineEmits<{ close: []; submitted: [] }>();

const contactName = ref("");
const phone = ref(rawPhone());
const city = ref(props.cityDefault || "深圳");
const note = ref("");
const error = ref("");
const submitting = ref(false);
const submitted = ref(false);

async function submit() {
  if (submitting.value) return;
  error.value = "";
  submitting.value = true;
  try {
    await submitConsultLead({
      planId: props.planId,
      planName: props.planName,
      renderJobId: props.renderJob?.id ?? null,
      styleName: props.renderJob?.styleName ?? null,
      phone: phone.value,
      contactName: contactName.value,
      city: city.value,
      note: note.value,
    });
    submitted.value = true;
    emit("submitted");
  } catch (err) {
    error.value = errorText(err);
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped>
.form { display: flex; flex-direction: column; gap: 12px; }
.context-card { display: flex; align-items: center; gap: 12px; padding: 10px; border: 1px solid var(--line); border-radius: 12px; background: var(--paper); }
.thumb { width: 84px; aspect-ratio: 4 / 3; border-radius: 8px; object-fit: cover; background: #e6dfd4; flex: none; }
.meta { display: flex; flex-direction: column; gap: 3px; }
.meta strong { font-size: 14px; color: var(--ink); }
.meta span { font-size: 12px; color: var(--muted); }
.row { display: flex; flex-direction: column; gap: 5px; font-size: 13px; color: var(--text); font-weight: 550; }
.done { display: flex; flex-direction: column; align-items: center; gap: 14px; padding: 12px 0 4px; text-align: center; }
.done-badge { display: grid; place-items: center; width: 52px; height: 52px; border-radius: 50%; background: var(--tint); color: var(--brand); }
.done p { color: var(--muted); font-size: 14px; }
</style>
