<template>
  <div class="studio-page">
    <!-- 唯一单层顶栏：与下方左右分栏严格对齐 -->
    <header class="studio-header">
      <div class="studio-header-left">
        <button type="button" class="btn sm" @click="$emit('back')">返回</button>
        <strong class="studio-title">AI 效果图工作室</strong>
        <span v-if="quota" class="quota-pill">
          今日剩余 {{ quota.remaining }}/{{ quota.daily_limit }} 次
        </span>
      </div>

      <div class="mobile-tabs">
        <button type="button" class="tab-btn" :class="{ active: mobileTab === 'chat' }" @click="mobileTab = 'chat'">
          对话创作
        </button>
        <button type="button" class="tab-btn" :class="{ active: mobileTab === 'results' }" @click="openResultInStage()">
          成果 ({{ succeededCount }})
        </button>
      </div>

      <!-- 顶栏右区：页签居左，房间选择胶囊固定居右，两个页签位置完全统一 -->
      <div class="studio-header-stage">
        <div class="segmented-tabs" role="tablist" aria-label="右侧舞台切换">
          <button
            type="button"
            role="tab"
            :aria-selected="rightTab === '3d'"
            class="seg-btn"
            :class="{ active: rightTab === '3d' }"
            @click="switchRightTab('3d')"
          >
            3D 实时取景
          </button>
          <button
            type="button"
            role="tab"
            :aria-selected="rightTab === 'results'"
            class="seg-btn"
            :class="{ active: rightTab === 'results' }"
            @click="switchRightTab('results')"
          >
            效果图成果 ({{ succeededCount }})
          </button>
        </div>

        <div v-if="rightTab === '3d'" class="preset-row header-rooms">
          <button
            type="button"
            class="chip sm"
            :class="{ active: !activePresetId }"
            @click="applyOverview()"
          >
            全屋
          </button>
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

        <div v-else-if="rightTab === 'results' && succeededJobs.length" class="preset-row header-rooms">
          <button
            type="button"
            class="chip sm"
            :class="{ active: roomFilter === 'all' }"
            @click="selectRoomFilter('all')"
          >
            全部 ({{ succeededJobs.length }})
          </button>
          <button
            v-for="room in resultRoomNames"
            :key="room"
            type="button"
            class="chip sm"
            :class="{ active: roomFilter === room }"
            @click="selectRoomFilter(room)"
          >
            {{ room }}
          </button>
        </div>
      </div>
    </header>

    <div class="studio-body">
      <!-- 左侧：AI 对话创作区 -->
      <section class="chat-pane" :class="{ 'mobile-hidden': mobileTab !== 'chat' }">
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

        <div class="composer-dock">
          <div v-if="refineTarget" class="refine-banner">
            <span>正在微调：{{ refineTarget.room_label }} v{{ refineTarget.version ?? 1 }}</span>
            <button type="button" class="cancel-refine-btn" @click="cancelRefine">
              ✕ 取消微调
            </button>
          </div>

          <div v-if="styles.length" class="style-row" role="group" aria-label="装修风格">
            <button
              v-for="style in styles"
              :key="style.id"
              type="button"
              class="chip sm"
              :class="{ active: selectedStyleId === style.id }"
              @click="selectedStyleId = style.id"
            >
              {{ style.name }}
            </button>
          </div>

          <div v-if="refineTarget" class="prompt-row" role="group" aria-label="微调快捷词">
            <button
              v-for="chip in REFINE_PROMPTS"
              :key="chip.id"
              type="button"
              class="chip sm prompt-chip"
              :class="{ active: selectedRefineIds.includes(chip.id) }"
              @click="toggleRefinePrompt(chip.id)"
            >
              {{ chip.label }}
            </button>
          </div>
          <div v-else class="prompt-row" role="group" aria-label="光影与氛围快捷词">
            <button
              v-for="chip in LIGHTING_PROMPTS"
              :key="chip.id"
              type="button"
              class="chip sm prompt-chip"
              :class="{ active: selectedLightingId === chip.id }"
              @click="toggleLightingPrompt(chip.id)"
            >
              {{ chip.label }}
            </button>
            <span class="prompt-divider" aria-hidden="true" />
            <button
              v-for="chip in DETAIL_PROMPTS"
              :key="chip.id"
              type="button"
              class="chip sm prompt-chip"
              :class="{ active: selectedDetailIds.includes(chip.id) }"
              @click="toggleDetailPrompt(chip.id)"
            >
              {{ chip.label }}
            </button>
          </div>

          <form class="chat-composer" @submit.prevent="sendMessage()">
            <input
              ref="promptInputEl"
              v-model.trim="draftPrompt"
              type="text"
              :disabled="generating"
              :placeholder="refineTarget ? '选择上方快捷词或输入微调要求…' : '可直接生成，或选上方快捷词并补充想法…'"
            />
            <button
              type="submit"
              class="btn primary composer-submit"
              :disabled="generating || (Boolean(refineTarget) && !canSubmitRefine)"
            >
              {{ generating ? "生成中…" : refineTarget ? "发送微调" : "生成效果图" }}
            </button>
          </form>
        </div>
      </section>

      <!-- 右侧：全高双页签舞台（无多余顶栏） -->
      <section class="stage-pane" :class="{ 'mobile-hidden': mobileTab === 'chat' && !mobileStageOpen }">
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
            readonly
          />
          <div class="frame-guide" aria-hidden="true">
            4:3 取景框 · {{ activePreset ? activePreset.label : "全屋全景" }}
          </div>
        </div>

        <div v-show="rightTab === 'results'" class="stage-results-wrap">
          <ResultGallery
            :jobs="jobs"
            :selected-id="selectedGalleryJobId"
            :room-filter="roomFilter"
            @select="onSelectGalleryJob"
            @refine="onStartRefine"
            @consult="openConsult"
            @back-to-stage="switchRightTab('3d')"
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
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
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
import {
  DETAIL_PROMPTS,
  LIGHTING_PROMPTS,
  REFINE_PROMPTS,
  composeRenderPrompt,
  summarizePromptSelection,
} from "./renderPrompts";
import {
  hasActiveRenderJobs,
  isJobInFlight,
  loadPersistedChat,
  savePersistedChat,
  syncActiveRenderFlag,
} from "./renderSessionStore";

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
  resetCamera: () => void;
  captureAiBaseFrame: () => Promise<AiBaseFrameCapture>;
} | null>(null);
const chatListEl = ref<HTMLElement | null>(null);
const promptInputEl = ref<HTMLInputElement | null>(null);

const styles = ref<StyleTemplate[]>([]);
const selectedStyleId = ref("");
const quota = ref<QuotaSummary | null>(null);
const jobs = ref<RenderJobListItem[]>([]);
const selectedGalleryJobId = ref<string | null>(null);
const refineTargetId = ref<string | null>(null);
const roomFilter = ref("all");

const rightTab = ref<"3d" | "results">("3d");
const mobileTab = ref<"chat" | "results">("chat");
const mobileStageOpen = ref(true);
const draftPrompt = ref("");
const selectedLightingId = ref<string | null>(null);
const selectedDetailIds = ref<string[]>([]);
const selectedRefineIds = ref<string[]>([]);
const generating = ref(false);
const consultOpen = ref(false);
const consultJob = ref<RenderJobListItem | null>(null);

const cameraPresets = computed(() => recommendRoomCameras(props.document));
const activePresetId = ref("");
const activePreset = computed(() =>
  activePresetId.value
    ? (cameraPresets.value.find((p) => p.id === activePresetId.value) ?? null)
    : null,
);
const activeStyle = computed(
  () => styles.value.find((s) => s.id === selectedStyleId.value) ?? styles.value[0] ?? null,
);
const sceneData = computed(() =>
  buildPlanScene3DData(props.document, { assets3d: props.catalog.assets_3d }),
);
const succeededJobs = computed(() =>
  jobs.value.filter((j) => j.status === "SUCCEEDED" && j.result_image_url),
);
const succeededCount = computed(() => succeededJobs.value.length);
const resultRoomNames = computed(() => [
  ...new Set(succeededJobs.value.map((j) => j.room_label || "空间")),
]);
const selectedGalleryJob = computed(
  () =>
    succeededJobs.value.find((j) => j.id === selectedGalleryJobId.value) ??
    succeededJobs.value[0] ??
    null,
);
const refineTarget = computed(
  () => jobs.value.find((j) => j.id === refineTargetId.value && j.status === "SUCCEEDED") ?? null,
);
const canSubmitRefine = computed(
  () => Boolean(draftPrompt.value.trim()) || selectedRefineIds.value.length > 0,
);

const WELCOME_MESSAGE: ChatMessage = {
  id: "welcome",
  role: "ai",
  text: "你好！在右侧 3D 舞台调好视角，在下方选好风格和快捷提示词，直接点击「生成效果图」即可出图；出图后还可以继续对话微调灯光、窗帘或材质。",
};

const messages = ref<ChatMessage[]>(loadPersistedChat(props.userPlanId) ?? [WELCOME_MESSAGE]);

watch(refineTargetId, (next, prev) => {
  if (next !== prev) selectedRefineIds.value = [];
});

watch(
  messages,
  (list) => {
    savePersistedChat(props.userPlanId, list);
  },
  { deep: true },
);

let pollTimer = 0;
let unmounted = false;
onBeforeUnmount(() => {
  unmounted = true;
  window.clearTimeout(pollTimer);
});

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
    actions.push({ label: "预约设计师", primary: true, run: () => openConsult(selectedGalleryJob.value) });
  } else {
    actions.push({ label: "重新生成", primary: true, run: () => void sendMessage(retryPrompt) });
  }
  pushMessage({ role: "ai", text, isError: true, actions });
}

function switchRightTab(tab: "3d" | "results") {
  rightTab.value = tab;
  if (tab === "3d") {
    // 切回 3D 实时取景时自动退出微调态，回到新拍模式
    refineTargetId.value = null;
  } else if (selectedGalleryJob.value) {
    // 切到成果页时自动绑定当前查看的成片
    selectedGalleryJobId.value = selectedGalleryJob.value.id;
    refineTargetId.value = selectedGalleryJob.value.id;
  }
}

function applyOverview() {
  activePresetId.value = "";
  rightTab.value = "3d";
  refineTargetId.value = null;
  sceneRef.value?.resetCamera();
}

function applyPreset(preset: RoomCameraPreset) {
  activePresetId.value = preset.id;
  rightTab.value = "3d";
  // 选择户型房间视角后自动切回新拍模式
  refineTargetId.value = null;
  sceneRef.value?.setCameraPose(preset.eye, preset.target, preset.fovV);
}

function selectRoomFilter(room: string) {
  roomFilter.value = room;
  const matching =
    room === "all"
      ? succeededJobs.value
      : succeededJobs.value.filter((j) => (j.room_label || "空间") === room);
  if (matching.length && !matching.some((j) => j.id === selectedGalleryJobId.value)) {
    selectedGalleryJobId.value = matching[0].id;
    refineTargetId.value = matching[0].id;
  }
}

function toggleLightingPrompt(id: string) {
  selectedLightingId.value = selectedLightingId.value === id ? null : id;
}

function toggleDetailPrompt(id: string) {
  const list = selectedDetailIds.value;
  selectedDetailIds.value = list.includes(id) ? list.filter((item) => item !== id) : [...list, id];
}

function toggleRefinePrompt(id: string) {
  const list = selectedRefineIds.value;
  selectedRefineIds.value = list.includes(id) ? list.filter((item) => item !== id) : [...list, id];
}

function cancelRefine() {
  refineTargetId.value = null;
  selectedRefineIds.value = [];
  rightTab.value = "3d";
}

function onSelectGalleryJob(id: string) {
  selectedGalleryJobId.value = id;
  refineTargetId.value = id;
}

function onStartRefine(job: RenderJobListItem) {
  selectedGalleryJobId.value = job.id;
  refineTargetId.value = job.id;
  mobileTab.value = "chat";
  void nextTick(() => promptInputEl.value?.focus());
}

function openResultInStage(jobId?: string) {
  if (jobId) {
    selectedGalleryJobId.value = jobId;
    refineTargetId.value = jobId;
    roomFilter.value = "all";
  } else if (selectedGalleryJob.value) {
    selectedGalleryJobId.value = selectedGalleryJob.value.id;
    refineTargetId.value = selectedGalleryJob.value.id;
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
  if (nextJobs) {
    jobs.value = nextJobs;
    syncActiveRenderFlag(nextJobs);
  }
}

async function pollUntilTerminal(jobId: string, promptUsed: string) {
  hasActiveRenderJobs.value = true;
  for (let i = 0; i < 90; i++) {
    await new Promise<void>((resolve) => {
      pollTimer = window.setTimeout(resolve, 2000);
    });
    if (unmounted) return;
    const detail: RenderJob | null = await withSession(() => api.getRenderJob(jobId)).catch(() => null);
    if (unmounted) return;
    if (!detail) continue;
    if (detail.status === "SUCCEEDED") {
      await refreshJobsAndQuota();
      roomFilter.value = "all";
      selectedGalleryJobId.value = detail.id;
      refineTargetId.value = detail.id;
      rightTab.value = "results";
      pushMessage({
        role: "ai",
        text: `已完成 ${detail.room_label || "空间"}（${detail.style_template?.name || ""} · v${detail.version ?? 1}）效果图，已自动切换至右侧成果区。`,
        imageUrl: detail.result_image_url,
        jobId: detail.id,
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

async function resumeInFlightJob(inFlight: RenderJobListItem, reasonText?: string) {
  if (generating.value) return;
  generating.value = true;
  try {
    const last = messages.value[messages.value.length - 1];
    const alreadyNotified = last?.role === "ai" && !last.isError && last.text.includes("正在为您");
    if (!alreadyNotified) {
      pushMessage({
        role: "ai",
        text:
          reasonText ??
          `检测到 ${inFlight.room_label || "空间"} 效果图正在生成中，已自动恢复进度跟踪…`,
      });
    }
    await pollUntilTerminal(inFlight.id, inFlight.user_prompt || "");
  } finally {
    generating.value = false;
  }
}

async function sendMessage(overridePrompt?: string) {
  if (generating.value) return;
  const target = refineTarget.value;
  const style = activeStyle.value;
  const preset = activePreset.value;
  const promptInput = {
    isRefinement: Boolean(target),
    lightingId: selectedLightingId.value,
    detailIds: selectedDetailIds.value,
    refineIds: selectedRefineIds.value,
    manualText: draftPrompt.value,
  };
  const userText =
    overridePrompt !== undefined ? overridePrompt.trim() : composeRenderPrompt(promptInput);
  const displaySummary =
    overridePrompt !== undefined ? overridePrompt.trim() : summarizePromptSelection(promptInput);

  if (!style) {
    pushAiError("暂未加载到可用风格，请稍后刷新页面重试。");
    return;
  }
  if (target && !userText) {
    showToast("请先选择快捷词或输入希望微调的内容");
    promptInputEl.value?.focus();
    return;
  }

  if (overridePrompt === undefined) {
    draftPrompt.value = "";
    if (target) selectedRefineIds.value = [];
  }
  pushMessage({
    role: "user",
    text: target
      ? `微调 ${target.room_label || "空间"} v${target.version ?? 1}：${displaySummary}`
      : `生成 ${preset?.label || "全屋全景"} · ${style.name}${displaySummary ? `（${displaySummary}）` : ""}`,
  });

  generating.value = true;
  try {
    let baseBlob: Blob | null = null;
    let previewBlob: Blob | null = null;
    let clayCategories: string[] = [];

    if (!target) {
      if (!sceneRef.value) {
        pushAiError("3D 舞台尚未就绪，请稍候再试。", "SCENE_NOT_READY", userText);
        return;
      }
      const capture = await sceneRef.value.captureAiBaseFrame();
      baseBlob = capture.blob;
      previewBlob = capture.previewBlob;
      clayCategories = capture.clayCategories;
    }

    const created = await withSession(() =>
      api.createRenderJob(
        {
          user_plan_id: props.userPlanId || null,
          room_id: target?.room_id || preset?.roomId || "room-main",
          room_type: preset?.roomType || "living_room",
          room_label: target?.room_label || preset?.roomName || "全屋全景",
          focal_zone: preset?.focalZone || null,
          style_template_id: style.id,
          clay_categories: clayCategories,
          user_prompt: userText || null,
          parent_job_id: target?.id || null,
        },
        baseBlob,
        newId(),
        previewBlob,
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
    if (
      error instanceof ApiError &&
      (error.code === "ROOM_RENDER_IN_PROGRESS" || (error.status === 409 && error.code !== "QUOTA_EXCEEDED"))
    ) {
      await refreshJobsAndQuota();
      const inFlight = jobs.value.find((j) => isJobInFlight(j.status));
      if (inFlight) {
        pushMessage({
          role: "ai",
          text: `${inFlight.room_label || "该房间"}已有效果图正在生成中，已自动接入当前进度…`,
        });
        await pollUntilTerminal(inFlight.id, inFlight.user_prompt || userText);
        return;
      }
    }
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
  scrollChat();

  // 若切页/刷新回来时仍有进行中的任务，自动接回并继续轮询
  const inFlight = jobs.value.find((j) => isJobInFlight(j.status));
  if (inFlight) {
    void resumeInFlightJob(inFlight);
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
  display: grid;
  grid-template-columns: clamp(400px, 35%, 480px) 1fr;
  flex: none;
  height: 54px;
  border-bottom: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.studio-header-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 0 16px;
  border-right: 1px solid var(--line, #e4ddd2);
}

.studio-title {
  font-size: 15px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.quota-pill {
  flex: none;
  margin-left: auto;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--paper-2, #f5f1ea);
  font-size: 12px;
  color: var(--ink-2, #4d463e);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.studio-header-stage {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-width: 0;
  padding: 0 16px;
}

.segmented-tabs {
  display: inline-flex;
  align-items: center;
  flex: none;
  padding: 2px;
  border-radius: 8px;
  border: 1px solid var(--line, #e4ddd2);
  background: var(--paper-2, #f5f1ea);
}

.seg-btn {
  height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-size: 13px;
  font-weight: 600;
  color: var(--ink-3, #6f675d);
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.15s, color 0.15s;
}

.seg-btn.active {
  background: #fff;
  color: var(--ink, #2c2620);
  box-shadow: 0 1px 2px rgba(44, 38, 32, 0.08);
}

.header-rooms {
  flex: 1;
  min-width: 0;
  justify-content: flex-end;
  padding-bottom: 0;
  scrollbar-width: none;
}

.header-rooms::-webkit-scrollbar {
  display: none;
}

.mobile-tabs {
  display: none;
  gap: 6px;
}

.tab-btn {
  padding: 6px 10px;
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

.studio-body {
  display: grid;
  grid-template-columns: clamp(400px, 35%, 480px) 1fr;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.chat-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  border-right: 1px solid var(--line, #e4ddd2);
  background: #fff;
}

.composer-dock {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--line, #e4ddd2);
  background: var(--paper, #faf7f2);
}

.style-row,
.prompt-row,
.preset-row {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  scrollbar-width: none;
  padding-bottom: 1px;
}

.style-row::-webkit-scrollbar,
.prompt-row::-webkit-scrollbar,
.preset-row::-webkit-scrollbar {
  display: none;
}

.prompt-divider {
  flex: none;
  width: 1px;
  height: 14px;
  background: var(--line, #e4ddd2);
  margin: 0 2px;
}

.chip {
  flex: none;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--line, #e4ddd2);
  background: #fff;
  font-size: 13px;
  color: var(--ink-2, #4d463e);
  cursor: pointer;
  white-space: nowrap;
}

.chip.active {
  border-color: var(--accent, #b5542c);
  background: var(--accent, #b5542c);
  color: #fff;
}

.chip.prompt-chip {
  background: rgba(255, 255, 255, 0.72);
  border-style: dashed;
}

.chip.prompt-chip.active {
  border-style: solid;
  border-color: var(--accent, #b5542c);
  background: #fdf3ec;
  color: #8f3e1d;
  font-weight: 500;
}

.chip.sm {
  height: 28px;
  padding: 0 12px;
  font-size: 12px;
}

.refine-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 8px;
  background: #fdf3ec;
  color: #8f3e1d;
  font-size: 12px;
}

.cancel-refine-btn {
  flex: none;
  padding: 2px 8px;
  border-radius: 6px;
  border: 1px solid #eccdb8;
  background: rgba(255, 255, 255, 0.85);
  color: #8f3e1d;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.cancel-refine-btn:hover {
  background: #fff;
}

.chat-messages {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.bubble {
  flex-shrink: 0;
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
  width: min(100%, 240px);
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
  align-items: center;
  gap: 8px;
}

.chat-composer input {
  flex: 1;
  min-width: 0;
  height: 38px;
  padding: 0 12px;
  border: 1px solid var(--line, #e4ddd2);
  border-radius: 9px;
  background: #fff;
  font: inherit;
  font-size: 13px;
}

.composer-submit {
  height: 38px;
  padding: 0 16px;
  border-radius: 9px;
  font-size: 13px;
}

.composer-submit:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.stage-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  background: #f4efe8;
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
  height: 32px;
  padding: 0 12px;
  border-radius: 8px;
  font-size: 13px;
}

@media (max-width: 860px) {
  .studio-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 12px;
  }

  .studio-header-left {
    padding: 0;
    border-right: 0;
  }

  .studio-header-stage {
    display: none;
  }

  .mobile-tabs {
    display: flex;
  }

  .studio-body {
    grid-template-columns: 1fr;
  }

  .mobile-hidden {
    display: none;
  }
}
</style>
