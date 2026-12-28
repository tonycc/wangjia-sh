<template>
  <div class="studio" :class="{ phone }">
    <!-- 顶栏：桌面端保持极简；手机端提供「对话创作 / 成果」切换 -->
    <header class="studio-bar">
      <button class="icon-btn" aria-label="返回编辑" @click="$emit('close')">
        <Icon name="back" />
      </button>
      <div class="studio-heading">
        <strong>AI 效果图</strong>
        <span v-if="!phone" class="plan-sub">{{ planName }}</span>
      </div>

      <div v-if="phone" class="segment mobile-switch" role="tablist">
        <button :class="{ on: mobileSpace === 'create' }" @click="mobileSpace = 'create'">对话创作</button>
        <button :class="{ on: mobileSpace === 'results', pulse: resultsPulse }" @click="openResultsTab()">
          成果<span v-if="succeededCount" class="tab-count">{{ succeededCount }}</span>
        </button>
      </div>

      <div class="bar-right">
        <span class="quota-pill" :class="{ empty: quota.remaining === 0 }">
          {{ phone ? `${quota.remaining}/${quota.limit}` : `今日剩余 ${quota.remaining}/${quota.limit} 次` }}
        </span>
        <button v-if="!phone" class="btn small consult-top" @click="openConsult(currentGalleryJob ?? latestSucceededJob)">
          <Icon name="phone" :size="15" />预约设计
        </button>
      </div>
    </header>

    <!-- 主工作区：桌面端为「左 AI 对话（~45%）+ 右 双页签舞台（3D 取景 ｜ 效果图成果，~55%）」 -->
    <div class="workspace">
      <!-- 左侧：AI 设计对话协作者 -->
      <aside v-show="!phone || mobileSpace === 'create'" class="chat-pane">
        <!-- 手机端顶部可折叠 3D 取景条 -->
        <div v-if="phone" class="mobile-stage-bar" @click="stageCollapsed = !stageCollapsed">
          <span class="stage-dot" />
          <strong>{{ activePreset?.label || "3D 取景" }}</strong>
          <span class="toggle-text">{{ stageCollapsed ? "展开 3D 取景" : "收起" }}</span>
          <Icon name="down" :size="16" :style="{ transform: stageCollapsed ? 'rotate(-90deg)' : '' }" />
        </div>
        <div v-if="phone && !stageCollapsed" class="mobile-stage-wrap">
          <div class="focal-strip">
            <button
              v-for="preset in presets"
              :key="preset.id"
              class="chip"
              :class="{ on: activePresetId === preset.id && !refiningJob }"
              @click="selectPreset(preset)"
            >
              {{ preset.label }}
            </button>
          </div>
          <div class="frame-4x3 mobile-frame">
            <PlanScene3D
              :scene-data="sceneData"
              :selected-id="null"
              :selected-wall-room-id="null"
              :placing="null"
              :move-target="noopNull"
              :place-at="noopNull"
              :wall-mount-at="noopNull"
              showcase
              @ready="onSceneReady"
            />
          </div>
        </div>

        <div ref="chatScrollEl" class="chat-stream">
          <div class="chat-inner">
            <!-- 欢迎引导消息 -->
            <div class="msg ai">
              <div class="avatar"><Icon name="spark" :size="16" /></div>
              <div class="bubble">
                <p>在右侧「3D 实时取景」选好角度，选个风格或直接输入想法即可生成效果图；成片展示在右侧「效果图成果」页签，看着大图就能在这里继续对话微调。</p>
                <div class="quick-group">
                  <button
                    v-for="s in STYLE_TEMPLATES"
                    :key="s.id"
                    class="style-chip"
                    :class="{ on: selectedStyleId === s.id }"
                    @click="pickStyle(s.id)"
                  >
                    <i class="swatch-dot" :style="{ background: s.swatch, borderColor: s.accent }" />
                    {{ s.name }}
                  </button>
                </div>
                <div class="prompt-starters">
                  <button
                    v-for="tip in INITIAL_PROMPTS"
                    :key="tip"
                    class="starter-btn"
                    @click="sendMessage(tip)"
                  >
                    “{{ tip }}”
                  </button>
                </div>
              </div>
            </div>

            <!-- 对话流 -->
            <template v-for="item in messages" :key="item.id">
              <!-- 用户消息 -->
              <div v-if="item.role === 'user'" class="msg user">
                <div class="bubble user-bubble">
                  <div v-if="item.imageUrl" class="msg-thumb-row">
                    <img :src="item.imageUrl" class="msg-thumb" alt="输入底图" />
                    <div class="msg-thumb-meta">
                      <span class="mode-tag">{{ item.isRefine ? `微调 v${item.sourceVersion}` : "3D 实时取景" }}</span>
                      <strong>{{ item.focalLabel }} · {{ item.styleName }}</strong>
                    </div>
                  </div>
                  <p v-if="item.text" class="msg-text">{{ item.text }}</p>
                </div>
              </div>

              <!-- AI 生成中 -->
              <div v-else-if="item.pending" class="msg ai">
                <div class="avatar"><Icon name="spark" :size="16" /></div>
                <div class="bubble pending-bubble">
                  <div class="pending-row">
                    <div class="spinner" />
                    <div>
                      <strong>{{ item.isRefine ? "正在按你的要求微调细节…" : "正在将 3D 视角渲染为写实效果图…" }}</strong>
                      <span>保留墙地面定制材质与家具摆位</span>
                    </div>
                  </div>
                </div>
              </div>

              <!-- AI 成功回复（紧凑卡，大图常驻右侧成果页签） -->
              <div v-else-if="item.job && item.job.status === 'SUCCEEDED' && item.job.resultImageUrl" class="msg ai">
                <div class="avatar"><Icon name="spark" :size="16" /></div>
                <div class="bubble result-bubble">
                  <p class="msg-text">{{ item.job.aiSummary }}</p>
                  <button
                    class="mini-result-card"
                    :class="{ active: rightTab === 'results' && gallerySelectedId === item.job.id }"
                    @click="openInResults(item.job)"
                  >
                    <img :src="item.job.resultImageUrl" :alt="item.job.focalLabel" />
                    <div class="mini-result-info">
                      <strong>{{ item.job.focalLabel }} · v{{ item.job.version }}</strong>
                      <span>{{ item.job.styleName }} · 点击在右侧查看</span>
                    </div>
                  </button>
                </div>
              </div>

              <!-- AI 失败/错误提示气泡（渲染相关异常全部收敛在对话流内，不弹 toast） -->
              <div v-else-if="item.errorText || (item.job && item.job.status === 'FAILED')" class="msg ai">
                <div class="avatar warn-av"><Icon name="warn" :size="16" /></div>
                <div class="bubble fail-bubble">
                  <p>{{ item.errorText || item.job?.failureReason }}</p>
                  <div class="fail-actions">
                    <button
                      v-if="item.job && item.job.status === 'FAILED'"
                      class="act-btn"
                      :disabled="generating"
                      @click="retryFailed(item.job)"
                    >
                      <Icon name="refresh" :size="14" />重新生成
                    </button>
                    <button
                      v-else-if="item.errorCode === 409"
                      class="act-btn"
                      @click="openConsult(currentGalleryJob ?? latestSucceededJob)"
                    >
                      <Icon name="phone" :size="14" />预约设计师免费出方案
                    </button>
                    <button
                      v-else-if="item.errorCode === 422"
                      class="act-btn"
                      :disabled="generating"
                      @click="sendMessage(item.retryPrompt || '')"
                    >
                      <Icon name="refresh" :size="14" />重新抓取并生成
                    </button>
                  </div>
                </div>
              </div>
            </template>
          </div>
        </div>

        <!-- 底部对话输入底座 -->
        <div class="composer">
          <div class="composer-inner">
            <div v-if="refiningJob" class="refine-suggestions">
              <button
                v-for="s in REFINE_SUGGESTIONS"
                :key="s"
                class="suggest-pill"
                :disabled="generating"
                @click="sendMessage(s)"
              >
                {{ s }}
              </button>
            </div>

            <div class="context-strip">
              <div v-if="refiningJob" class="ctx-pill refining">
                <img v-if="refiningJob.resultImageUrl" :src="refiningJob.resultImageUrl" alt="" />
                <span>微调：{{ refiningJob.focalLabel }} · v{{ refiningJob.version }}</span>
                <button aria-label="切回 3D 新视角" @click="switchTo3D()"><Icon name="close" :size="13" /></button>
              </div>
              <button v-else class="ctx-pill" @click="switchTo3D()">
                <Icon name="camera" :size="14" />
                <span>{{ activePreset?.label || "当前 3D 视角" }}</span>
              </button>

              <div class="style-popover-wrap">
                <button class="ctx-pill style-trigger" @click.stop="styleMenuOpen = !styleMenuOpen">
                  <i class="swatch-dot" :style="{ background: currentStyle.swatch, borderColor: currentStyle.accent }" />
                  <span>{{ currentStyle.name }}</span>
                  <Icon name="down" :size="13" />
                </button>
                <div v-if="styleMenuOpen" class="style-popover" @click.stop>
                  <button
                    v-for="s in STYLE_TEMPLATES"
                    :key="s.id"
                    :class="{ on: selectedStyleId === s.id }"
                    @click="pickStyle(s.id); styleMenuOpen = false"
                  >
                    <i class="swatch-dot" :style="{ background: s.swatch, borderColor: s.accent }" />
                    <span>{{ s.name }}</span>
                  </button>
                </div>
              </div>
            </div>

            <form class="input-row" @submit.prevent="sendMessage()">
              <textarea
                v-model="draftInput"
                rows="1"
                maxlength="160"
                :placeholder="refiningJob ? '看着右侧大图直接说修改要求，例如：灯光再暖一点…' : '补充光影或软装要求（留空直接按右侧 3D 视角生成）'"
                :disabled="generating"
                @keydown.enter.exact.prevent="!$event.isComposing && sendMessage()"
              />
              <button
                type="submit"
                class="send-btn"
                :disabled="generating || (!refiningJob && !sceneReady)"
                :aria-label="refiningJob ? '发送微调指令' : '生成效果图'"
              >
                <Icon :name="generating ? 'refresh' : 'send'" :size="18" />
              </button>
            </form>
          </div>
        </div>
      </aside>

      <!-- 右侧：共用舞台窗口（桌面端顶部页签切换「3D 实时取景 ｜ 效果图成果」；手机端在成果 Tab 下显示成果） -->
      <section v-show="!phone || mobileSpace === 'results'" class="right-stage">
        <!-- 桌面端右侧窗口顶部页签栏 -->
        <div v-if="!phone" class="stage-tabs-bar">
          <div class="segment stage-tabs" role="tablist" aria-label="右侧舞台切换">
            <button
              role="tab"
              :aria-selected="rightTab === 'camera'"
              :class="{ on: rightTab === 'camera' }"
              @click="switchTo3D()"
            >
              <Icon name="camera" :size="15" />3D 实时取景
            </button>
            <button
              role="tab"
              :aria-selected="rightTab === 'results'"
              :class="{ on: rightTab === 'results', pulse: resultsPulse }"
              @click="openResultsTab()"
            >
              <Icon name="gallery" :size="15" />效果图成果
              <span v-if="succeededCount" class="tab-count">{{ succeededCount }}</span>
            </button>
          </div>
        </div>

        <!-- 页签 1：3D 实时取景（v-show 保持 WebGL 上下文常驻，切回零延迟） -->
        <div v-if="!phone" v-show="rightTab === 'camera'" class="camera-tab-body">
          <div class="focal-strip" role="tablist" aria-label="空间焦点机位">
            <button
              v-for="preset in presets"
              :key="preset.id"
              class="chip"
              :class="{ on: activePresetId === preset.id }"
              @click="selectPreset(preset)"
            >
              {{ preset.label }}
            </button>
          </div>

          <div class="viewport-box">
            <div class="frame-4x3">
              <PlanScene3D
                :scene-data="sceneData"
                :selected-id="null"
                :selected-wall-room-id="null"
                :placing="null"
                :move-target="noopNull"
                :place-at="noopNull"
                :wall-mount-at="noopNull"
                showcase
                @ready="onSceneReady"
              />
              <div class="reticle" :class="{ grid: showGrid }" aria-hidden="true">
                <span class="corner tl" /><span class="corner tr" />
                <span class="corner bl" /><span class="corner br" />
              </div>
              <div class="stage-hud-bottom">
                <span class="hud-chip">4:3 取景 · 拖动微调视角</span>
                <div class="hud-actions">
                  <button class="hud-btn" :class="{ on: showGrid }" @click="showGrid = !showGrid">构图线</button>
                  <button class="hud-btn" @click="resetCurrentCamera">复位</button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 页签 2：效果图成果 -->
        <ResultGallery
          v-show="phone ? mobileSpace === 'results' : rightTab === 'results'"
          :jobs="jobs"
          :selected-id="gallerySelectedId"
          :phone="phone"
          embedded
          @select="onGallerySelect"
          @refine="onMobileRefine"
          @consult="openConsult"
          @go-create="switchTo3D()"
        />
      </section>
    </div>

    <ConsultModal
      v-if="consultOpen"
      :plan-id="planId"
      :plan-name="planName"
      :city-default="cityDefault"
      :render-job="consultJob"
      @close="consultOpen = false"
      @submitted="showToast('预约已收到，设计师将尽快联系您')"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import * as THREE from "three";
import type { Document } from "@tonycc/plan-editor";
import PlanScene3D, { type SceneView } from "@plan-editor-vue/PlanScene3D.vue";
import type { PlanScene3DData } from "@plan-editor-vue/planScene3d";
import { errorText, showToast, withSession } from "../app";
import { newId } from "../id";
import {
  ApiError,
  STYLE_TEMPLATES,
  createRenderJob,
  getTodayQuota,
  listRenderJobs,
  type RenderJobRecord,
} from "../server";
import Icon from "../ui/Icon.vue";
import ConsultModal from "./ConsultModal.vue";
import ResultGallery from "./ResultGallery.vue";
import { recommendFocalCameras, type FocalCameraPreset } from "./renderCameras";

interface ChatMessage {
  id: string;
  role: "user" | "ai";
  text?: string;
  imageUrl?: string;
  focalLabel?: string;
  styleName?: string;
  isRefine?: boolean;
  sourceVersion?: number;
  pending?: boolean;
  job?: RenderJobRecord;
  errorText?: string;
  errorCode?: number;
  retryPrompt?: string;
}

const INITIAL_PROMPTS = [
  "按当前视角出图，加上午后自然阳光",
  "整体柔和温馨一些，突出木质纹理质感",
];
const REFINE_SUGGESTIONS = [
  "灯光更温暖柔和",
  "采光再明亮通透些",
  "木纹调深更沉稳",
  "增加绿植与软装氛围",
];

const props = defineProps<{
  planId: string;
  planName: string;
  cityDefault?: string;
  document: Document;
  sceneData: PlanScene3DData;
  phone: boolean;
}>();
const emit = defineEmits<{ close: []; updated: [] }>();

const noopNull = () => null;

const rightTab = ref<"camera" | "results">("camera");
const mobileSpace = ref<"create" | "results">("create");
const resultsPulse = ref(false);
const stageCollapsed = ref(false);
const showGrid = ref(false);
const styleMenuOpen = ref(false);

const presets = computed(() => recommendFocalCameras(props.document));
const activePresetId = ref(presets.value[0]?.id ?? "");
const selectedStyleId = ref(STYLE_TEMPLATES[1].id);
const currentStyle = computed(
  () => STYLE_TEMPLATES.find((s) => s.id === selectedStyleId.value) ?? STYLE_TEMPLATES[0],
);

const jobs = ref<RenderJobRecord[]>(listRenderJobs(props.planId));
const quota = ref(getTodayQuota());
const gallerySelectedId = ref<string | null>(null);
const refiningJob = ref<RenderJobRecord | null>(null);
const draftInput = ref("");
const generating = ref(false);
const messages = ref<ChatMessage[]>([]);
const chatScrollEl = ref<HTMLElement | null>(null);

const consultOpen = ref(false);
const consultJob = ref<RenderJobRecord | null>(null);

const activePreset = computed(
  () => presets.value.find((p) => p.id === activePresetId.value) ?? presets.value[0] ?? null,
);
const succeededCount = computed(
  () => jobs.value.filter((j) => j.status === "SUCCEEDED" && j.resultImageUrl).length,
);
const latestSucceededJob = computed(
  () => jobs.value.find((j) => j.status === "SUCCEEDED" && j.resultImageUrl) ?? null,
);
const currentGalleryJob = computed(
  () => jobs.value.find((j) => j.id === gallerySelectedId.value) ?? null,
);

let viewHandle: SceneView | null = null;
let rafId = 0;
const sceneReady = ref(false);

function applyCamera(preset: FocalCameraPreset) {
  if (!viewHandle) return;
  const { camera, controls } = viewHandle;
  const ctrl = controls as unknown as {
    enableDamping: boolean;
    enablePan: boolean;
    minDistance: number;
    maxDistance: number;
    maxPolarAngle: number;
    minPolarAngle: number;
    target: THREE.Vector3;
    update: () => void;
  };
  camera.fov = preset.fovV;
  camera.position.set(preset.eye.x, preset.eye.y, preset.eye.z);
  ctrl.target.set(preset.target.x, preset.target.y, preset.target.z);
  ctrl.enableDamping = true;
  ctrl.enablePan = true;
  ctrl.minDistance = 0.6;
  ctrl.maxDistance = 12;
  ctrl.maxPolarAngle = Math.PI * 0.56;
  ctrl.minPolarAngle = Math.PI * 0.25;
  camera.updateProjectionMatrix();
  ctrl.update();
}

function selectPreset(preset: FocalCameraPreset) {
  activePresetId.value = preset.id;
  refiningJob.value = null;
  applyCamera(preset);
}

function resetCurrentCamera() {
  if (activePreset.value) applyCamera(activePreset.value);
}

function pickStyle(styleId: string) {
  selectedStyleId.value = styleId;
}

/** 切回「3D 实时取景」页签时自动回到新视角拍摄模式。 */
function switchTo3D() {
  rightTab.value = "camera";
  mobileSpace.value = "create";
  refiningJob.value = null;
}

/** 切到「效果图成果」页签时，左侧对话自动锚定当前正在查看的成果便于直接微调。 */
function openResultsTab() {
  rightTab.value = "results";
  mobileSpace.value = "results";
  resultsPulse.value = false;
  const target = currentGalleryJob.value ?? latestSucceededJob.value;
  if (target) {
    gallerySelectedId.value = target.id;
    refiningJob.value = target;
    selectedStyleId.value = target.styleId;
  }
}

function openInResults(job: RenderJobRecord) {
  gallerySelectedId.value = job.id;
  refiningJob.value = job;
  selectedStyleId.value = job.styleId;
  rightTab.value = "results";
  mobileSpace.value = "results";
  resultsPulse.value = false;
}

function onGallerySelect(id: string) {
  gallerySelectedId.value = id;
  const found = jobs.value.find((j) => j.id === id && j.status === "SUCCEEDED");
  if (found) {
    refiningJob.value = found;
    selectedStyleId.value = found.styleId;
  }
}

function onMobileRefine(job: RenderJobRecord) {
  refiningJob.value = job;
  selectedStyleId.value = job.styleId;
  mobileSpace.value = "create";
  stageCollapsed.value = true;
}

function onSceneReady(view: SceneView) {
  viewHandle = view;
  view.scene.background = new THREE.Color(0xf4efe6);
  view.controls.enabled = true;
  if (activePreset.value) applyCamera(activePreset.value);
  sceneReady.value = true;

  const loop = () => {
    rafId = window.requestAnimationFrame(loop);
    view.controls.update();
    view.renderer.render(view.scene, view.camera);
  };
  loop();
}

function captureFrame(): { dataUrl: string; clayCategories: string[] } {
  if (!viewHandle) return { dataUrl: "", clayCategories: [] };
  const { renderer, scene, camera } = viewHandle;
  const r = renderer as unknown as {
    domElement: HTMLCanvasElement;
    getSize: (target: THREE.Vector2) => THREE.Vector2;
    getPixelRatio: () => number;
    setPixelRatio: (value: number) => void;
    setSize: (w: number, h: number, updateStyle?: boolean) => void;
    render: (s: THREE.Scene, c: THREE.PerspectiveCamera) => void;
  };
  const prevSize = new THREE.Vector2();
  r.getSize(prevSize);
  const prevPixelRatio = r.getPixelRatio();
  const prevAspect = camera.aspect;

  camera.aspect = 4 / 3;
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld();
  const camAny = camera as unknown as { projectionMatrix: THREE.Matrix4; matrixWorldInverse: THREE.Matrix4 };
  const threeAny = THREE as unknown as {
    Frustum: new () => { setFromProjectionMatrix: (m: THREE.Matrix4) => void; containsPoint: (p: THREE.Vector3) => boolean };
    Matrix4: new () => { multiplyMatrices: (a: THREE.Matrix4, b: THREE.Matrix4) => THREE.Matrix4 };
  };
  const frustum = new threeAny.Frustum();
  const projScreenMatrix = new threeAny.Matrix4().multiplyMatrices(
    camAny.projectionMatrix,
    camAny.matrixWorldInverse,
  );
  frustum.setFromProjectionMatrix(projScreenMatrix);
  const visibleLabels = new Set<string>();
  for (const node of props.sceneData.furniture) {
    if (node.isOutside || node.isVirtualWindowCurtain) continue;
    const pt = new THREE.Vector3(node.position.x, node.position.y + node.height / 2, node.position.z);
    if (frustum.containsPoint(pt)) visibleLabels.add(node.label);
  }

  r.setPixelRatio(1);
  r.setSize(1280, 960, false);
  r.render(scene, camera);
  const dataUrl = r.domElement.toDataURL("image/jpeg", 0.88);

  r.setPixelRatio(prevPixelRatio);
  r.setSize(prevSize.x, prevSize.y, false);
  camera.aspect = prevAspect;
  camera.updateProjectionMatrix();
  r.render(scene, camera);

  return { dataUrl, clayCategories: [...visibleLabels] };
}

async function scrollChatBottom() {
  await nextTick();
  if (chatScrollEl.value) {
    chatScrollEl.value.scrollTop = chatScrollEl.value.scrollHeight;
  }
}

async function pushAiError(message: string, errorCode?: number, retryPrompt?: string) {
  messages.value.push({
    id: newId(),
    role: "ai",
    errorText: message,
    errorCode,
    retryPrompt,
  });
  await scrollChatBottom();
}

async function sendMessage(quickText?: string, overrideRetry?: RenderJobRecord) {
  if (generating.value) return;
  const text = (quickText ?? draftInput.value).trim();
  const parent = overrideRetry ? null : refiningJob.value;
  if (parent && !text) {
    await pushAiError("请告诉我你想微调的细节，或直接点击输入框上方的快捷词。");
    return;
  }

  const preset = activePreset.value;
  if (!parent && !overrideRetry && !preset) {
    await pushAiError("当前方案没有可出图的空间，请先在户型中添加有效房间。");
    return;
  }

  let baseImageUrl = "";
  let clayCategories: string[] = [];
  let roomId = preset?.roomId ?? "";
  let roomName = preset?.roomName ?? "";
  let focalLabel = preset?.label ?? "";

  if (parent) {
    baseImageUrl = parent.baseImageUrl;
    clayCategories = parent.clayCategories;
    roomId = parent.roomId;
    roomName = parent.roomName;
    focalLabel = parent.focalLabel;
  } else if (overrideRetry) {
    baseImageUrl = overrideRetry.baseImageUrl;
    clayCategories = overrideRetry.clayCategories;
    roomId = overrideRetry.roomId;
    roomName = overrideRetry.roomName;
    focalLabel = overrideRetry.focalLabel;
  } else {
    const captured = captureFrame();
    if (!captured.dataUrl) {
      await pushAiError("3D 取景画布尚未就绪，请稍候片刻再试。");
      return;
    }
    baseImageUrl = captured.dataUrl;
    clayCategories = captured.clayCategories;
  }

  if (quickText === undefined) draftInput.value = "";
  if (props.phone) stageCollapsed.value = true;

  const style = currentStyle.value;
  messages.value.push({
    id: newId(),
    role: "user",
    text: text || (parent ? "" : `按「${style.name}」生成效果图`),
    imageUrl: parent?.resultImageUrl ?? baseImageUrl,
    focalLabel,
    styleName: style.name,
    isRefine: Boolean(parent),
    sourceVersion: parent?.version,
  });

  const pendingId = newId();
  messages.value.push({
    id: pendingId,
    role: "ai",
    pending: true,
    isRefine: Boolean(parent),
  });
  await scrollChatBottom();

  generating.value = true;
  try {
    const job = await withSession(() =>
      createRenderJob({
        planId: props.planId,
        roomId,
        roomName,
        focalLabel,
        styleId: style.id,
        baseImageUrl,
        clayCategories,
        userPrompt: text,
        parentJob: parent,
      }),
    );
    const idx = messages.value.findIndex((m) => m.id === pendingId);
    if (!job) {
      if (idx >= 0) messages.value.splice(idx, 1);
      return;
    }
    if (idx >= 0) {
      messages.value[idx] = { id: pendingId, role: "ai", job };
    }
    jobs.value = listRenderJobs(props.planId);
    quota.value = getTodayQuota();
    emit("updated");

    if (job.status === "SUCCEEDED") {
      gallerySelectedId.value = job.id;
      refiningJob.value = job;
      if (!props.phone) {
        rightTab.value = "results";
      } else {
        resultsPulse.value = true;
        window.setTimeout(() => { resultsPulse.value = false; }, 1800);
      }
    }
    await scrollChatBottom();
  } catch (error) {
    const idx = messages.value.findIndex((m) => m.id === pendingId);
    const code = error instanceof ApiError ? error.status : undefined;
    const msg: ChatMessage = {
      id: pendingId,
      role: "ai",
      errorText: errorText(error),
      errorCode: code,
      retryPrompt: text,
    };
    if (idx >= 0) messages.value[idx] = msg;
    else messages.value.push(msg);
    quota.value = getTodayQuota();
    await scrollChatBottom();
  } finally {
    generating.value = false;
  }
}

function retryFailed(job: RenderJobRecord) {
  selectedStyleId.value = job.styleId;
  void sendMessage(job.userPrompt || `按「${job.styleName}」重新生成`, job);
}

function openConsult(job: RenderJobRecord | null) {
  consultJob.value = job;
  consultOpen.value = true;
}

const closePopovers = () => { styleMenuOpen.value = false; };
onMounted(() => {
  quota.value = getTodayQuota();
  document.addEventListener("click", closePopovers);
});
onBeforeUnmount(() => {
  if (rafId) window.cancelAnimationFrame(rafId);
  document.removeEventListener("click", closePopovers);
});
</script>

<style scoped>
.studio { position: fixed; inset: 0; z-index: 40; display: flex; flex-direction: column; background: var(--paper); }
.studio-bar { display: flex; flex: none; align-items: center; gap: 10px; height: 54px; padding: 0 16px 0 10px; border-bottom: 1px solid var(--line); background: #fff; }
.studio-heading { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.studio-heading strong { font-size: 16px; color: var(--ink); white-space: nowrap; }
.plan-sub { font-size: 13px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 220px; }

.bar-right { display: flex; align-items: center; gap: 10px; margin-left: auto; }
.quota-pill { padding: 4px 10px; border-radius: 99px; background: var(--tint); color: var(--brand-deep); font-size: 12px; font-weight: 600; white-space: nowrap; }
.quota-pill.empty { background: #fbe9e9; color: var(--danger); }
.consult-top { border-color: var(--accent); color: var(--brand-deep); background: var(--tint); }
.consult-top:hover { background: #f6e0d2; }

/* 主工作区：桌面端左 45% AI 对话 + 右 55% 双页签舞台 */
.workspace { display: flex; flex: 1; min-height: 0; }
.chat-pane { display: flex; flex: 0 0 clamp(420px, 44vw, 520px); flex-direction: column; border-right: 1px solid var(--line); background: #fff; min-height: 0; }
.chat-stream { flex: 1; overflow-y: auto; padding: 18px 20px; }
.chat-inner { display: flex; flex-direction: column; gap: 14px; }

.msg { display: flex; gap: 9px; align-items: flex-start; }
.msg.user { justify-content: flex-end; }
.avatar { display: grid; place-items: center; flex: none; width: 30px; height: 30px; border-radius: 10px; background: var(--tint); color: var(--brand); }
.avatar.warn-av { background: #fbe9e9; color: var(--danger); }

.bubble { max-width: calc(100% - 40px); padding: 11px 13px; border-radius: 14px; background: var(--paper); color: var(--ink); font-size: 14px; line-height: 1.5; }
.user-bubble { max-width: 86%; background: var(--ink); color: #fff; border-bottom-right-radius: 4px; }
.msg-text { white-space: pre-wrap; word-break: break-word; }

.quick-group { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.style-chip { display: inline-flex; align-items: center; gap: 6px; height: 29px; padding: 0 10px; border: 1px solid var(--line); border-radius: 99px; background: #fff; font-size: 12px; font-weight: 550; color: var(--ink); }
.style-chip.on { border-color: var(--brand); background: var(--tint); color: var(--brand-deep); }
.swatch-dot { width: 11px; height: 11px; border-radius: 50%; border: 1px solid; flex: none; }

.prompt-starters { display: flex; flex-direction: column; gap: 6px; margin-top: 10px; }
.starter-btn { padding: 7px 10px; border: 1px dashed #d3c6b2; border-radius: 9px; background: rgba(255, 255, 255, 0.72); color: var(--text); font-size: 12px; text-align: left; }
.starter-btn:hover { border-color: var(--brand); color: var(--brand-deep); background: #fff; }

.msg-thumb-row { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.msg-thumb { width: 62px; aspect-ratio: 4 / 3; border-radius: 6px; object-fit: cover; flex: none; }
.msg-thumb-meta { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.mode-tag { font-size: 11px; color: #f6c4a8; }
.msg-thumb-meta strong { font-size: 12px; color: #fff; font-weight: 550; }

.pending-bubble { width: 100%; }
.pending-row { display: flex; align-items: center; gap: 12px; }
.pending-row strong { display: block; font-size: 13px; color: var(--ink); }
.pending-row span { font-size: 12px; color: var(--muted); }
.spinner { width: 22px; height: 22px; flex: none; border: 2.5px solid #d6c8b6; border-top-color: var(--brand); border-radius: 50%; animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.result-bubble { width: 100%; display: flex; flex-direction: column; gap: 8px; }
.mini-result-card { display: flex; align-items: center; gap: 10px; padding: 6px; border: 1px solid var(--line); border-radius: 10px; background: #fff; text-align: left; transition: border-color 0.15s; }
.mini-result-card:hover, .mini-result-card.active { border-color: var(--brand); background: var(--tint); }
.mini-result-card img { width: 84px; aspect-ratio: 4 / 3; border-radius: 6px; object-fit: cover; flex: none; }
.mini-result-info { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.mini-result-info strong { font-size: 13px; color: var(--ink); }
.mini-result-info span { font-size: 12px; color: var(--muted); }

.fail-bubble { display: flex; flex-direction: column; gap: 8px; background: #fdf1f1; color: var(--danger); }
.fail-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.act-btn { display: inline-flex; align-items: center; align-self: flex-start; gap: 4px; height: 29px; padding: 0 10px; border: 1px solid var(--line); border-radius: 8px; background: #fff; color: var(--ink); font-size: 12px; font-weight: 550; }

/* 底部对话输入底座 */
.composer { flex: none; padding: 10px 16px 14px; border-top: 1px solid var(--line); background: #fff; }
.composer-inner { display: flex; flex-direction: column; gap: 8px; }
.refine-suggestions { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 2px; }
.refine-suggestions::-webkit-scrollbar { display: none; }
.suggest-pill { flex: none; height: 27px; padding: 0 10px; border-radius: 99px; border: 1px solid var(--line); background: var(--paper); color: var(--text); font-size: 12px; }
.suggest-pill:hover { border-color: var(--accent); color: var(--brand-deep); background: var(--tint); }

.context-strip { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ctx-pill { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 10px; border-radius: 99px; border: 1px solid var(--line); background: var(--paper); color: var(--ink); font-size: 12px; font-weight: 550; max-width: 100%; }
.ctx-pill.refining { border-color: var(--accent); background: var(--tint); color: var(--brand-deep); padding-left: 4px; }
.ctx-pill.refining img { width: 22px; height: 18px; border-radius: 4px; object-fit: cover; }
.ctx-pill.refining button { display: grid; place-items: center; width: 18px; height: 18px; border-radius: 50%; }
.ctx-pill.refining button:hover { background: rgba(185, 87, 47, 0.16); }

.style-popover-wrap { position: relative; }
.style-popover { position: absolute; left: 0; bottom: calc(100% + 6px); z-index: 10; width: 148px; padding: 5px; border: 1px solid var(--line); border-radius: 11px; background: #fff; box-shadow: 0 12px 28px rgba(44, 38, 32, 0.18); display: flex; flex-direction: column; gap: 2px; }
.style-popover button { display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 10px; border-radius: 7px; font-size: 13px; text-align: left; }
.style-popover button:hover { background: var(--paper); }
.style-popover button.on { background: var(--tint); color: var(--brand-deep); font-weight: 600; }

.input-row { display: flex; align-items: flex-end; gap: 8px; padding: 6px 6px 6px 12px; border: 1px solid #d9ccb9; border-radius: 13px; background: #fff; }
.input-row:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(208, 110, 68, 0.15); }
.input-row textarea { flex: 1; border: 0; outline: none; resize: none; background: none; font: inherit; font-size: 14px; line-height: 1.45; max-height: 84px; padding: 5px 0; color: var(--ink); }
.send-btn { display: grid; place-items: center; flex: none; width: 36px; height: 36px; border-radius: 10px; background: var(--brand); color: #fff; }
.send-btn:hover:not(:disabled) { background: var(--brand-deep); }

/* 右侧双页签大画幅舞台 */
.right-stage { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; background: #ede6da; }
.stage-tabs-bar { display: flex; flex: none; align-items: center; justify-content: center; height: 48px; padding: 0 16px; border-bottom: 1px solid var(--line); background: #fff; }
.stage-tabs button { display: inline-flex; align-items: center; gap: 6px; padding: 0 16px; }
.stage-tabs button.pulse { animation: tabPulse 0.9s ease 2; }
@keyframes tabPulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(185, 87, 47, 0); }
  50% { box-shadow: 0 0 0 4px rgba(185, 87, 47, 0.25); }
}
.tab-count { display: inline-grid; place-items: center; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 99px; background: var(--brand); color: #fff; font-size: 11px; font-weight: 650; }

.camera-tab-body { display: flex; flex: 1; flex-direction: column; min-height: 0; padding: 14px 18px 18px; gap: 12px; }
.focal-strip { display: flex; gap: 8px; overflow-x: auto; flex: none; padding-bottom: 2px; }
.focal-strip::-webkit-scrollbar { display: none; }

.viewport-box { display: flex; flex: 1; align-items: center; justify-content: center; min-height: 0; }
.frame-4x3 { position: relative; width: min(100%, calc((100vh - 190px) * 4 / 3)); aspect-ratio: 4 / 3; max-height: 100%; border-radius: 14px; overflow: hidden; background: #e8e1d5; box-shadow: 0 14px 36px rgba(44, 38, 32, 0.16); }
.frame-4x3 :deep(.scene-3d-shell) { width: 100%; height: 100%; }

.reticle { position: absolute; inset: 14px; pointer-events: none; }
.reticle.grid {
  background-image:
    linear-gradient(to right, rgba(255, 255, 255, 0.32) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(255, 255, 255, 0.32) 1px, transparent 1px);
  background-size: 33.33% 33.33%;
}
.corner { position: absolute; width: 18px; height: 18px; border-color: rgba(255, 255, 255, 0.82); border-style: solid; border-width: 0; }
.corner.tl { top: 0; left: 0; border-top-width: 2px; border-left-width: 2px; }
.corner.tr { top: 0; right: 0; border-top-width: 2px; border-right-width: 2px; }
.corner.bl { bottom: 0; left: 0; border-bottom-width: 2px; border-left-width: 2px; }
.corner.br { bottom: 0; right: 0; border-bottom-width: 2px; border-right-width: 2px; }

.stage-hud-bottom { position: absolute; left: 12px; right: 12px; bottom: 12px; z-index: 2; display: flex; align-items: center; justify-content: space-between; pointer-events: none; }
.hud-chip { padding: 4px 10px; border-radius: 99px; background: rgba(28, 24, 20, 0.56); color: #fff; font-size: 12px; }
.hud-actions { display: flex; gap: 6px; pointer-events: auto; }
.hud-btn { height: 28px; padding: 0 10px; border-radius: 8px; background: rgba(255, 255, 255, 0.88); color: var(--ink); font-size: 12px; font-weight: 550; }
.hud-btn.on { background: var(--brand); color: #fff; }

/* 手机端布局 */
.studio.phone .studio-bar { height: 52px; padding: 0 10px 0 4px; gap: 6px; }
.mobile-switch button { height: 30px; padding: 0 11px; font-size: 13px; display: inline-flex; align-items: center; gap: 4px; }
.studio.phone .workspace { flex-direction: column; }
.studio.phone .chat-pane { flex: 1; width: 100%; border-right: 0; }
.studio.phone .right-stage { flex: 1; width: 100%; }
.mobile-stage-bar { display: flex; flex: none; align-items: center; gap: 8px; height: 40px; padding: 0 14px; border-bottom: 1px solid var(--line); background: #fff; font-size: 13px; cursor: pointer; }
.stage-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--brand); }
.toggle-text { margin-left: auto; color: var(--muted); font-size: 12px; }
.mobile-stage-wrap { display: flex; flex-direction: column; gap: 8px; padding: 8px 12px 12px; background: #ede6da; border-bottom: 1px solid var(--line); }
.mobile-frame { width: 100%; border-radius: 10px; }
.studio.phone .chat-stream { padding: 12px; }
.studio.phone .composer { padding: 8px 10px calc(10px + env(safe-area-inset-bottom)); }
</style>
