<template>
  <Modal title="预约设计师深度出图与报价" :width="440" @close="$emit('close')">
    <div v-if="renderImageUrl" class="lead-preview">
      <img :src="renderImageUrl" alt="关联效果图" />
      <div class="lead-preview-meta">
        <strong>{{ roomLabel || "当前方案" }}</strong>
        <span>{{ styleName || "定制风格" }}</span>
      </div>
    </div>

    <form class="lead-form" @submit.prevent="submit">
      <label class="lead-field">
        <span>称呼</span>
        <input v-model.trim="contactName" type="text" placeholder="如：王先生 / 李女士" required maxlength="32" />
      </label>
      <label class="lead-field">
        <span>手机号</span>
        <input v-model.trim="phone" type="tel" placeholder="11 位手机号" required maxlength="11" />
      </label>
      <label class="lead-field">
        <span>所在城市</span>
        <input v-model.trim="city" type="text" placeholder="如：上海" required maxlength="32" />
      </label>
      <label class="lead-field">
        <span>需求补充（选填）</span>
        <textarea v-model.trim="note" rows="3" placeholder="期望预算、入住时间或喜欢的材质风格" maxlength="300" />
      </label>

      <p v-if="errorMsg" class="lead-error" role="alert">{{ errorMsg }}</p>

      <div class="lead-actions">
        <button type="button" class="btn" @click="$emit('close')">取消</button>
        <button type="submit" class="btn primary" :disabled="submitting">
          {{ submitting ? "提交中…" : "提交预约" }}
        </button>
      </div>
    </form>
  </Modal>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { api } from "../api/client";
import { errorText, withSession } from "../session";
import Modal from "../ui/Modal.vue";

const props = defineProps<{
  userPlanId?: string | null;
  renderJobId?: string | null;
  styleTemplateId?: string | null;
  renderImageUrl?: string | null;
  roomLabel?: string | null;
  styleName?: string | null;
}>();

const emit = defineEmits<{
  close: [];
  submitted: [];
}>();

const contactName = ref("");
const phone = ref("");
const city = ref("");
const note = ref("");
const submitting = ref(false);
const errorMsg = ref("");

async function submit() {
  errorMsg.value = "";
  if (!/^1\d{10}$/.test(phone.value)) {
    errorMsg.value = "请输入正确的 11 位手机号";
    return;
  }
  submitting.value = true;
  try {
    const res = await withSession(() =>
      api.createLead({
        contact_name: contactName.value,
        phone: phone.value,
        city: city.value,
        note: note.value || null,
        user_plan_id: props.userPlanId || null,
        render_job_id: props.renderJobId || null,
        style_template_id: props.styleTemplateId || null,
      }),
    );
    if (res) {
      emit("submitted");
      emit("close");
    }
  } catch (error) {
    errorMsg.value = errorText(error);
  } finally {
    submitting.value = false;
  }
}
</script>

<style scoped>
.lead-preview {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px;
  margin-bottom: 16px;
  border-radius: 10px;
  background: var(--paper-2, #f5f1ea);
}

.lead-preview img {
  width: 84px;
  aspect-ratio: 4 / 3;
  object-fit: cover;
  border-radius: 6px;
}

.lead-preview-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 13px;
}

.lead-preview-meta span {
  color: var(--ink-3, #6f675d);
}

.lead-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.lead-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: var(--ink-2, #4d463e);
}

.lead-field span {
  font-weight: 500;
}

.lead-field input,
.lead-field textarea {
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--line, #e4ddd2);
  border-radius: 10px;
  background: #fff;
  color: var(--ink, #2c2620);
  font: inherit;
  font-size: 14px;
  outline: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.lead-field input {
  height: 40px;
}

.lead-field textarea {
  resize: vertical;
  min-height: 78px;
  line-height: 1.5;
}

.lead-field input:focus,
.lead-field textarea:focus {
  border-color: var(--accent, #b5542c);
  box-shadow: 0 0 0 3px rgba(181, 84, 44, 0.12);
}

.lead-field input::placeholder,
.lead-field textarea::placeholder {
  color: #a99e90;
}

.lead-error {
  margin: 0;
  color: var(--danger, #c23b2b);
  font-size: 13px;
}

.lead-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 6px;
}
</style>
