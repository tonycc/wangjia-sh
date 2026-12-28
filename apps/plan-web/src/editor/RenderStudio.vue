<template>
  <div class="studio-page">
    <header class="studio-header">
      <div class="studio-header-left">
        <button type="button" class="btn sm" @click="$emit('back')">返回户型编辑</button>
        <strong>AI 效果图工作室</strong>
        <span v-if="quota" class="quota-pill">
          今日剩余 {{ quota.remaining }}/{{ quota.daily_limit }} 次
        </span>
      </div>
      <div class="mobile-tabs">
        <button type="button" class="tab-btn" :class="{ active: mobileTab === 'chat' }" @click="mobileTab = 'chat'">
          对话创作
        </button>
        <button type="button" class="tab-btn" :class="{ active: mobileTab === 'results' }" @click="mobileTab = 'results'">
          成果 ({{ succeededCount }})
        </button>
      </div>
      <div v-if="rightTab === '3d' && cameraPresets.length" class="preset-row header-presets">
        <button
          v-for="preset in cameraPresets"
          :key="preset.id"
          type="button"
          class="chip sm"
          :class="{ active: activePresetId === preset.id }"
          @click="applyPreset(preset)"
        >
          {{ preset.label }}
        </button>
      </div>
      <button type="button" class="btn primary sm consult-btn" @click="openConsult(selectedGalleryJob)">
        预约设计师
      </button>
    </header>

    <div class="studio-body">
      <!-- 左侧：AI 对话创作区（桌面 ~45%，420-520px） -->
      <section class="chat-pane" :class="{ 'mobile-hidden': mobileTab !== 'chat' }">
        <div class="chat-controls">
          <div class="style-row">
            <button
              v-for="style in styles"
              :key="style.id"
              type="button"
              class="chip"
              :class="{ active: selectedStyleId === style.id }"
              @click="selectedStyleId = style.id"
            >
              {{ style.name }}
            </button>
          </div>
          <div v-if="refineTarget" class="refine-banner">
            <span>正在微调：{{ refineTarget.room_label }} v{{ refineTarget.version ?? 1 }}</span>
            <button type="button" class="link-btn" @click="refineTargetId = null">切回新拍视角</button>
          </div>
        </div>

        <div ref="chatListEl" class="chat-messages">
          <div
            v-for="msg in messages"
            :key="msg.id"
            class="bubble"
            :class="[msg.role, { error: msg.isError }]"
          >
            <p class="bubble-text">{{ msg.text }}</p>
            <img
              v-if="msg.imageUrl"
              :src="msg.imageUrl"
              alt="效果图"
              class="bubble-img"
              @click="openResultInStage(msg.jobId)"
            />
            <div v-if="msg.actions?.length" class="bubble-actions">
              <button
                v-for="act in msg.actions"
                :key="act.label"
                type="button"
                class="btn sm"
                :class="{ primary: act.primary }"
                @click="act.run()"
              >
                {{ act.label }}
              </button>
            </div>
          </div>
        </div>

        <form class="chat-composer" @submit.prevent="sendMessage()">
          <input
            v-model.trim="draftPrompt"
            type="text"
            :disabled="generating"
            :placeholder="refineTarget ? '描述微调要求，如：把窗帘换成米白色亚麻、灯光更暖…' : '可直接发送生成，或补充灯光/材质偏好…'"
          />
          <button type="submit" class="btn primary" :disabled="generating">
            {{ generating ? "生成中…" : refineTarget ? "发送微调" : "生成效果图" }}
          </button>
        </form>
      </section>

      <!-- 右侧：共享双页签舞台（3D 实时取景 | 效果图成果） -->
      <section class="stage-pane" :class="{ 'mobile-hidden': mobileTab === 'chat' && !mobileStageOpen }">
        <div class="stage-tabs">
          <div class="tab-group">
            <button
              type="button"
              class="tab-btn"
              :class="{ active: rightTab === '3d' }"
              @click="rightTab = '3d'"
            >
              3D 实时取景
            </button>
            <button
              type="button"
              class="tab-btn"
              :class="{ active: rightTab === 'results' }"
              @click="rightTab = 'results'"
            >
              效果图成果 ({{ succeededCount }})
            </button>
          </div>
        </div>

        <div v-show="rightTab === '3d'" class="stage-3d-wrap">
          <PlanScene3D
            ref="sceneRef"
            :scene-data="sceneData"
            :selected-id="null"
            :selected-wall-room-id="null"
            :placing="null"
            :move-target="noopNull"
            :place-at="noopNull"
            :wall-mount-at="noopNull"
          />
          <div class="frame-guide" aria-hidden="true">4:3 取景框</div>
        </div>

        <div v-show="rightTab === 'results'" class="stage-results-wrap">
          <ResultGallery
            :jobs="jobs"
            :selected-id="selectedGalleryJobId"
            @select="onSelectGalleryJob"
            @refine="onStartRefine"
            @consult="openConsult"
            @back-to-stage="rightTab = '3d'"
          />
        </div>
      </section>
    </div>

    <ConsultModal
      v-if="consultOpen"
      :user-plan-id="userPlanId"
      :render-job-id="consultJob?.id"
      :style-template-id="consultJob?.style_template?.id || selectedStyleId"
      :render-image-url="consultJob?.result_image_url"
      :room-label="consultJob?.room_label || activePreset?.roomName"
      :style-name="consultJob?.style_template?.name || activeStyle?.name"
      @close="consultOpen = false"
      @submitted="showToast('预约已收到，设计师将尽快联系您')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { recommendRoomCameras, type Document, type RoomCameraPreset } from "@tonycc/plan-editor";
import { buildPlanScene3DData, PlanScene3D, type AiBaseFrameCapture } from "@tonycc/plan-editor-vue";
import {
  ApiError,
  api,
  type FurnitureCatalog,
  type QuotaSummary,
  type RenderJob,
  type RenderJobListItem,
  type StyleTemplate,
} from "../api/client";
import { showToast } from "../feedback";
import { newId } from "../id";
import { withSession } from "../session";
import ConsultModal from "./ConsultModal.vue";
import ResultGallery from "./ResultGallery.vue";

interface ChatAction {
  label: string;
  primary?: boolean;
  run: () => void;
}
interface ChatMessage {
  id: string;
  role: "ai" | "user";
  text: string;
  imageUrl?: string | null;
  jobId?: string;
  isError?: boolean;
  actions?: ChatAction[];
}

const props = defineProps<{
  document: Document;
  catalog: FurnitureCatalog;
  userPlanId: string | null;
}>();

defineEmits<{ back: [] }>();

const noopNull = () => null;
const sceneRef = ref<{
  setCameraPose: (eye: RoomCameraPreset["eye"], target: RoomCameraPreset["target"], fovV?: number) => void;
  captureAiBaseFrame: () => Promise<AiBaseFrameCapture>;
} | null>(null);
const chatListEl = ref<HTMLElement | null>(null);

const styles = ref<StyleTemplate[]>([]);
const selectedStyleId = ref("");
const quota = ref<QuotaSummary | null>(null);
const jobs = ref<RenderJobListItem[]>([]);
const selectedGalleryJobId = ref<string | null>(null);
const refineTargetId = ref<string | null>(null);

const rightTab = ref<"3d" | "results">("3d");
const mobileTab = ref<"chat" | "results">("chat");
const mobileStageOpen = ref(true);
const draftPrompt = ref("");
const generating = ref(false);
const consultOpen = ref(false);
const consultJob = ref<RenderJobListItem | null>(null);

const cameraPresets = computed(() => recommendRoomCameras(props.document));
const activePresetId = ref("");
const activePreset = computed(
  () => cameraPresets.value.find((p) => p.id === activePresetId.value) ?? cameraPresets.value[0] ?? null,
);
const activeStyle = computed(
  () => styles.value.find((s) => s.id === selectedStyleId.value) ?? styles.value[0] ?? null,
);
const sceneData = computed(() =>
  buildPlanScene3DData(props.document, { assets3d: props.catalog.assets_3d }),
);
const succeededCount = computed(() => jobs.value.filter((j) => j.status === "SUCCEEDED").length);
const selectedGalleryJob = computed(
  () => jobs.value.find((j) => j.id === selectedGalleryJobId.value) ?? jobs.value.find((j) => j.status === "SUCCEEDED") ?? null,
);
const refineTarget = computed(
  () => jobs.value.find((j) => j.id === refineTargetId.value && j.status === "SUCCEEDED") ?? null,
);

const messages = ref<ChatMessage[]>([
  {
    id: "welcome",
    role: "ai",
    text: "你好！在右侧 3D 舞台选好房间视角和上方风格，直接点击「生成效果图」即可出图；出图后还可以继续对话微调灯光、窗帘或材质。",
  },
]);

let pollTimer = 0;
onBeforeUnmount(() => window.clearTimeout(pollTimer));

function scrollChat() {
  void nextTick(() => {
    if (chatListEl.value) chatListEl.value.scrollTop = chatListEl.value.scrollHeight;
  });
}

function pushMessage(msg: Omit<ChatMessage, "id">) {
  messages.value.push({ id: newId(), ...msg });
  scrollChat();
}

function pushAiError(text: string, code?: string, retryPrompt?: string) {
  const actions: ChatAction[] = [];
  if (code === "QUOTA_EXCEEDED" || code === "409") {
    actions.push({ label: "预约设计师出图", primary: true, run: () => openConsult(selectedGalleryJob.value) });
  } else {
    actions.push({ label: "重新生成", primary: true, run: () => void sendMessage(retryPrompt) });
  }
  pushMessage({ role: "ai", text, isError: true, actions });
}

function applyPreset(preset: RoomCameraPreset) {
  activePresetId.value = preset.id;
  rightTab.value = "3d";
  sceneRef.value?.setCameraPose(preset.eye, preset.target, preset.fovV);
}

function onSelectGalleryJob(id: string) {
  selectedGalleryJobId.value = id;
  refineTargetId.value = id;
}

function onStartRefine(job: RenderJobListItem) {
  selectedGalleryJobId.value = job.id;
  refineTargetId.value = job.id;
  mobileTab.value = "chat";
}

function openResultInStage(jobId?: string) {
  if (jobId) {
    selectedGalleryJobId.value = jobId;
    refineTargetId.value = jobId;
  }
  rightTab.value = "results";
  mobileTab.value = "results";
}

function openConsult(job: RenderJobListItem | null) {
  consultJob.value = job;
  consultOpen.value = true;
}

async function refreshJobsAndQuota() {
  const [nextQuota, nextJobs] = await Promise.all([
    withSession(() => api.getQuota()).catch(() => null),
    withSession(() => api.listRenderJobs(props.userPlanId || undefined)).catch(() => null),
  ]);
  if (nextQuota) quota.value = nextQuota;
  if (nextJobs) jobs.value = nextJobs;
}

async function pollUntilTerminal(jobId: string, promptUsed: string) {
  for (let i = 0; i < 90; i++) {
    await new Promise<void>((resolve) => {
      pollTimer = window.setTimeout(resolve, 2000);
    });
    const detail: RenderJob | null = await withSession(() => api.getRenderJob(jobId)).catch(() => null);
    if (!detail) continue;
    if (detail.status === "SUCCEEDED") {
      await refreshJobsAndQuota();
      selectedGalleryJobId.value = detail.id;
      refineTargetId.value = detail.id;
      rightTab.value = "results";
      pushMessage({
        role: "ai",
        text: `已完成 ${detail.room_label || "空间"}（${detail.style_template?.name || ""} · v${detail.version ?? 1}）效果图，已自动切换至右侧成果区。`,
        imageUrl: detail.result_image_url,
        jobId: detail.id,
        actions: [
          { label: "查看原视角对比", run: () => openResultInStage(detail.id) },
          { label: "预约设计师落地", primary: true, run: () => openConsult(selectedGalleryJob.value) },
        ],
      });
      return;
    }
    if (detail.status === "FAILED" || detail.status === "EXPIRED") {
      await refreshJobsAndQuota();
      pushAiError(
        detail.failure_summary || "效果图生成失败，本次额度已自动退还。",
        detail.failure_code || "FAILED",
        promptUsed,
      );
      return;
    }
  }
  pushAiError("生成耗时较长，请稍后在右侧「效果图成果」查看结果。", "TIMEOUT", promptUsed);
}

async function sendMessage(overridePrompt?: string) {
  if (generating.value) return;
  const userText = (overridePrompt ?? draftPrompt.value).trim();
  const target = refineTarget.value;
  const style = activeStyle.value;
  const preset = activePreset.value;

  if (!style) {
    pushAiError("暂未加载到可用风格，请稍后刷新页面重试。");
    return;
  }
  if (target && !userText) {
    pushAiError("请输入希望微调的内容（例如：把窗帘换成米白色亚麻、整体灯光更暖一些）。");
    return;
  }

  draftPrompt.value = "";
  pushMessage({
    role: "user",
    text: target
      ? `微调 ${target.room_label || "空间"} v${target.version ?? 1}：${userText}`
      : `生成 ${preset?.label || "当前视角"} · ${style.name}${userText ? `（${userText}）` : ""}`,
  });

  generating.value = true;
  try {
    let baseBlob: Blob | null = null;
    let clayCategories: string[] = [];

    if (!target) {
      if (!sceneRef.value) {
        pushAiError("3D 舞台尚未就绪，请稍候再试。", "SCENE_NOT_READY", userText);
        return;
      }
      const capture = await sceneRef.value.captureAiBaseFrame();
      baseBlob = capture.blob;
      clayCategories = capture.clayCategories;
    }

    const created = await withSession(() =>
      api.createRenderJob(
        {
          user_plan_id: props.userPlanId || null,
          room_id: target?.room_id || preset?.roomId || "room-main",
          room_type: preset?.roomType || "living_room",
          room_label: target?.room_label || preset?.roomName || "室内空间",
          focal_zone: preset?.focalZone || null,
          style_template_id: style.id,
          clay_categories: clayCategories,
          user_prompt: userText || null,
          parent_job_id: target?.id || null,
        },
        baseBlob,
        newId(),
      ),
    );
    if (!created) return;

    await refreshJobsAndQuota();
    pushMessage({
      role: "ai",
      text: target ? "已收到微调指令，正在为您生成新版本效果图…" : "已拍下当前 4:3 视角，正在为您渲染写实效果图…",
    });
    await pollUntilTerminal(created.id, userText);
  } catch (error) {
    if (error instanceof ApiError) {
      pushAiError(error.message, error.code, userText);
    } else {
      pushAiError(error instanceof Error ? error.message : "生成请求失败，请重试", "ERROR", userText);
    }
  } finally {
    generating.value = false;
  }
}

onMounted(async () => {
  const [styleList] = await Promise.all([
    withSession(() => api.listStyles()).catch(() => []),
    refreshJobsAndQuota(),
  ]);
  styles.value = styleList ?? [];
  if (styles.value.length && !selectedStyleId.value) {
    selectedStyleId.value = styles.value[0].id;
  }
  if (cameraPresets.value.length) {
    activePresetId.value = cameraPresets.value[0].id;
    void nextTick(() => applyPreset(cameraPresets.value[0]));
  }
});
</script>

<style scoped>
.studio-page {
  display: flex;
  flex: 1;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  background: var(--paper, #faf7f2);
}

.studio-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.studio-header-left {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.header-presets {
  flex: 1;
  min-width: 0;
  justify-content: flex-end;
  padding-bottom: 0;
  scrollbar-width: none;
}

.header-presets::-webkit-scrollbar {
  display: none;
}

.consult-btn {
  flex-shrink: 0;
}

.quota-pill {
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--paper-2, #f5f1ea);
  font-size: 12px;
  color: var(--ink-2, #4d463e);
}

.mobile-tabs {
  display: none;
  gap: 6px;
}

.studio-body {
  display: grid;
  grid-template-columns: minmax(380px, 460px) 1fr;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.chat-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.chat-controls {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--line, #e4ddd2);
}

.style-row,
.preset-row {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 2px;
}

.chip {
  flex: none;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  font-size: 13px;
  cursor: pointer;
}

.chip.active {
  border-color: var(--accent, #b5542c);
  background: var(--accent, #b5542c);
  color: #fff;
}

.chip.sm {
  padding: 4px 10px;
  font-size: 12px;
}

.refine-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 10px;
  border-radius: 8px;
  background: #fdf3ec;
  color: #8f3e1d;
  font-size: 12px;
}

.link-btn {
  border: 0;
  background: none;
  color: inherit;
  text-decoration: underline;
  cursor: pointer;
  font-size: 12px;
}

.chat-messages {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.bubble {
  max-width: 90%;
  padding: 10px 13px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.55;
}

.bubble.ai {
  align-self: flex-start;
  background: var(--paper-2, #f5f1ea);
  color: var(--ink, #2c2620);
}

.bubble.user {
  align-self: flex-end;
  background: var(--accent, #b5542c);
  color: #fff;
}

.bubble.error {
  background: #fff1f0;
  border: 1px solid #f5c2be;
  color: #a12b20;
}

.bubble-text {
  margin: 0;
}

.bubble-img {
  display: block;
  width: 100%;
  margin-top: 8px;
  aspect-ratio: 4 / 3;
  object-fit: cover;
  border-radius: 8px;
  cursor: pointer;
}

.bubble-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
  flex-wrap: wrap;
}

.chat-composer {
  display: flex;
  gap: 8px;
  padding: 12px 14px;
  border-top: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.chat-composer input {
  flex: 1;
  min-width: 0;
  padding: 9px 12px;
  border: 1px solid var(--line, #e4ddd2);
  border-radius: 9px;
  font: inherit;
}

.stage-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--paper, #faf7f2);
}

.stage-tabs {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--line, #e4ddd2);
  background: #fff;
  flex-wrap: wrap;
}

.tab-group {
  display: flex;
  gap: 6px;
}

.tab-btn {
  padding: 6px 12px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  color: var(--ink-2, #4d463e);
}

.tab-btn.active {
  background: var(--paper-2, #f5f1ea);
  border-color: var(--line, #e4ddd2);
  color: var(--ink, #2c2620);
}

.stage-3d-wrap,
.stage-results-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.frame-guide {
  position: absolute;
  left: 14px;
  top: 14px;
  padding: 4px 10px;
  border-radius: 6px;
  background: rgba(20, 18, 16, 0.55);
  color: #fff;
  font-size: 12px;
  pointer-events: none;
}

.btn.sm {
  padding: 6px 12px;
  font-size: 13px;
}

@media (max-width: 860px) {
  .mobile-tabs {
    display: flex;
  }

  .header-presets {
    display: none;
  }

  .studio-body {
    grid-template-columns: 1fr;
  }

  .mobile-hidden {
    display: none;
  }
}
</style>
