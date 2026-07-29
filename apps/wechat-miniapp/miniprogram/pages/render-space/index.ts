// 逐空间渲染效果页(所见机位=出图机位):选空间 → 3D 体块预览 + 机位缩略图 →
// 系统最佳机位/单指微调视角 → 渲染,机位经 room_cameras 直达后端控制图相机
// → 内联轮询 → 效果图。每个空间只保留一个最高分预设。
// 每空间独立 job/状态;一次只渲一个。plan/style 走 storage,snapshotId 走 URL(既有约定)。
import type {
  FloorPlanSearchResult,
  QuotaSummary,
  StructureLayout,
  StructureSnapshot,
  StyleTemplate,
} from "../../services/api";
import {
  createIdempotencyKey,
  createRenderJob,
  getErrorMessage,
  getRenderJob,
  getSelectedPlan,
  getSelectedRoomNameOverrides,
  getSelectedStyleTemplate,
  getStructureLayout,
  getStructureSnapshot,
  getTodayQuota,
  listUserRenderJobs,
  reverseRenderJobQuota,
  retryRenderScene,
} from "../../services/api";
import { env } from "../../config/env";
import {
  isRenderJobFailed,
  isRenderJobResultReady,
} from "../../models/render";
import type { CameraPreset } from "../../lib/floorplan/camera-presets";
import type { SpaceCore, SpaceState } from "../../lib/render-space/index";
import {
  buildSpaceCores,
  cameraSelectionHint,
  cameraStorageScope,
  cameraFromSceneParams,
  cameraKeyOf,
  downloadImageToTemp,
  isSpaceCameraSafe,
  readStoredCameras,
  sceneImageUrl,
  selectedCameraForSpace,
  showRenderChargeConfirm,
  waitMs,
  writeStoredCameras,
  type RenderJobResult,
} from "../../lib/render-space/index";
import type { ThreeFurnitureItem, ThreeSceneData } from "../../lib/floorplan/three-scene";
import { toThreeFurnitureItems, toThreeSceneData } from "../../lib/floorplan/three-scene";
import {
  localPreviewHash,
  viewportForCamera,
} from "../../lib/floorplan/viewport-contract";

const THUMB_RETRY_DELAY_MS = 500; // canvas 懒初始化未就绪时的缩略图重试间隔
const THUMB_MAX_ATTEMPTS = 6;

interface SpaceItem extends SpaceCore {
  state: SpaceState;
  imageUrl: string;
  presetIndex: number; // 当前最佳机位(固定为 0；-1 仅用于自定义/默认语义)
  renderedPresetIndex: number; // 当前效果图对应的机位(-1=尚未出图/默认构图)
  thumbs: string[]; // 与 presets 对齐的缩略图临时路径(空串=待生成)
  // 失败重试/冲正:绑定最近一次该空间任务与出图机位指纹
  jobId: string;
  sceneId: string;
  cameraKey: string;
}

type PresetView = { id: string; thumb: string };

type SpaceViewer = {
  renderFrame: () => void;
  snapshotView: (camera?: CameraPreset) => Promise<string>;
  waitFurnitureSettled: (timeoutMs?: number) => Promise<void>;
} | null;

Page({
  data: {
    loading: true,
    errorText: "",
    snapshotId: "",
    spaces: [] as SpaceItem[],
    active: null as SpaceItem | null,
    activeRoomId: "",
    sceneData: null as ThreeSceneData | null,
    furniture: [] as ThreeFurnitureItem[],
    // 大图始终平视出图机位(interior);进空间默认下方第一视角
    viewMode: "interior" as "overview" | "roomOverview" | "interior",
    viewerCamera: null as CameraPreset | null,
    viewerFovHorizontalDeg: 0,
    viewerNearMm: 50,
    viewerFarMm: 50000,
    cameraSelectionHint: "系统最佳视角",
    presetViews: [] as PresetView[],
    showViewer: false,
    showImage: false,
    renderDisabled: true,
    renderButtonText: "渲染该空间",
    renderProgress: 0,
    quota: null as QuotaSummary | null,
  },

  plan: null as FloorPlanSearchResult | null,
  style: null as StyleTemplate | null,
  layout: null as StructureLayout | null,
  structure: null as StructureSnapshot | null,
  cameraCacheScope: "",
  pollingTimer: null as number | null,
  progressTimer: null as number | null,
  // 每空间当前生效机位(含单指微调后的视线落点),渲染提交以此为准
  cameraByRoom: {} as Record<string, CameraPreset>,

  onLoad(query: Record<string, string | undefined>): void {
    const snapshotId = (query.snapshotId && decodeURIComponent(query.snapshotId)) || "";
    const plan = getSelectedPlan();
    const style = getSelectedStyleTemplate();
    if (!snapshotId || !plan || !style) {
      this.setData({ loading: false, errorText: "缺少渲染参数,请返回重新选择" });
      return;
    }
    this.plan = plan;
    this.style = style;
    this.setData({ snapshotId });
    void this.loadSpaces();
  },

  onUnload(): void {
    this.stopPolling();
    this.stopProgress();
  },

  async loadSpaces(): Promise<void> {
    const plan = this.plan;
    if (!plan) {
      return;
    }
    this.setData({ loading: true, errorText: "" });
    try {
      // 严格复用 URL snapshotId:布局覆盖与 3D 几何同源,禁止再 create 新快照导致出图脱节
      const [layout, structure, quota] = await Promise.all([
        getStructureLayout(this.data.snapshotId),
        getStructureSnapshot(this.data.snapshotId),
        getTodayQuota().catch(() => null),
      ]);
      this.layout = layout;
      this.structure = structure;
      this.cameraCacheScope = cameraStorageScope(plan.plan_id, layout);
      const spaces: SpaceItem[] = buildSpaceCores(layout, structure).map((core) => ({
        ...core,
        state: "idle" as SpaceState,
        imageUrl: "",
        presetIndex: 0,
        renderedPresetIndex: -1,
        thumbs: [],
        jobId: "",
        sceneId: "",
        cameraKey: "",
      }));
      if (spaces.length === 0) {
        this.setData({ loading: false, errorText: "没有可渲染的空间" });
        return;
      }
      // 恢复上次微调/选择的机位(按 plan 持久化,结构同源;非法值已按后端口径过滤)
      this.cameraByRoom = readStoredCameras(this.cameraCacheScope, spaces);
      this.setData({
        loading: false,
        spaces,
        quota,
      });
      this.selectSpace(spaces[0].roomId); // 默认进入第一个空间的 3D 预览
      // 先截机位缩略图再恢复历史任务:恢复 done 会卸载 3D,抢跑会导致缩略图永远空白
      await this.generateThumbs(spaces[0].roomId);
      await this.restoreRenderStates(plan.plan_id);
    } catch (error) {
      this.setData({ loading: false, errorText: getErrorMessage(error, "空间列表加载失败") });
    }
  },

  // 页面重进状态恢复:仅恢复「当前 structure_snapshot」上的任务(与布局/出图绑定一致)。
  // 按 scene 状态映射:SUCCEEDED→done;FAILED→failed;进行中→续轮询。每空间只取最新一条。
  async restoreRenderStates(planId: string): Promise<void> {
    const snapshotId = this.data.snapshotId;
    if (!snapshotId) {
      return;
    }
    try {
      const jobs = await listUserRenderJobs();
      const roomIds = new Set(this.data.spaces.map((space) => space.roomId));
      const candidates = (jobs ?? [])
        .filter((job) => job.floor_plan_snapshot?.source_plan_id === planId)
        .slice(0, 12);
      const processedRooms = new Set<string>();
      for (const item of candidates) {
        const job = await getRenderJob(item.id);
        // 列表项无 structure_snapshot:详情对齐当前快照,避免旧快照任务污染首次进页
        if (job.structure_snapshot?.id !== snapshotId) {
          continue;
        }
        for (const scene of job.scenes ?? []) {
          const roomId = scene.structure_room_id ?? "";
          if (!roomId || !roomIds.has(roomId) || processedRooms.has(roomId)) {
            continue;
          }
          const space = this.data.spaces.find((entry) => entry.roomId === roomId);
          if (!space || space.state === "rendering" || space.state === "done") {
            continue;
          }
          processedRooms.add(roomId);
          const sceneId = scene.id ?? "";
          const restoredCamera = cameraFromSceneParams(scene.camera_params);
          const key = cameraKeyOf(restoredCamera);
          if (scene.status === "SUCCEEDED") {
            this.applyRestoredDone(space, job, scene);
          } else if (scene.status === "FAILED" || isRenderJobFailed(job.status)) {
            this.updateSpace(roomId, {
              state: "failed",
              jobId: job.id,
              sceneId,
              cameraKey: key,
            });
          } else if (!isRenderJobResultReady(job.status)) {
            this.updateSpace(roomId, {
              state: "rendering",
              jobId: job.id,
              sceneId,
              cameraKey: key,
            });
            this.pollSpace(roomId, job.id);
          }
        }
      }
      // 恢复后重选当前空间:若被恢复为 done,大图落到出图机位平视展示效果图
      if (this.data.activeRoomId) {
        this.selectSpace(this.data.activeRoomId);
      }
    } catch {
      // 恢复失败不影响普通流程
    }
  },

  // 已完成任务恢复到空间:效果图 + 出图机位(camera_params 精确匹配预设下标,
  // 无匹配则把它作为该空间的当前机位,保证预览机位=出图机位)
  applyRestoredDone(
    space: SpaceItem,
    job: RenderJobResult,
    scene: NonNullable<RenderJobResult["scenes"]>[number],
  ): void {
    const url = sceneImageUrl(scene);
    if (!url) {
      this.updateSpace(space.roomId, {
        state: "failed",
        jobId: job.id,
        sceneId: scene.id ?? "",
        cameraKey: cameraKeyOf(cameraFromSceneParams(scene.camera_params)),
      });
      return;
    }
    const patch: Partial<SpaceItem> = {
      imageUrl: url,
      state: "done",
      jobId: job.id,
      sceneId: scene.id ?? "",
    };
    const camera = cameraFromSceneParams(scene.camera_params);
    if (camera) {
      patch.cameraKey = cameraKeyOf(camera);
      const matchIndex = space.presets.findIndex(
        (preset) =>
          Math.abs(preset.eyeXMm - camera.eyeXMm) < 1 &&
          Math.abs(preset.eyeYMm - camera.eyeYMm) < 1 &&
          Math.abs(preset.targetXMm - camera.targetXMm) < 1 &&
          Math.abs(preset.targetYMm - camera.targetYMm) < 1,
      );
      if (matchIndex >= 0) {
        patch.presetIndex = matchIndex;
        patch.renderedPresetIndex = matchIndex;
      } else {
        // 历史自定义机位仅作为结果身份保留，不覆盖新版策略选出的安全机位。
        patch.renderedPresetIndex = -1;
      }
    } else {
      patch.renderedPresetIndex = space.presetIndex;
      patch.cameraKey = "";
    }
    this.updateSpace(space.roomId, patch);
  },

  onTapSpace(e: WechatMiniprogram.TouchEvent): void {
    const roomId = String((e.currentTarget.dataset as { roomId: string }).roomId);
    this.selectSpace(roomId);
  },

  selectSpace(roomId: string): void {
    const found = this.data.spaces.find((item) => item.roomId === roomId);
    if (!found) {
      return;
    }
    // 已出图:回到出图机位平视(大图展示效果图);否则默认下方第一视角平视预览
    const selected = selectedCameraForSpace(found, this.cameraByRoom);
    const isRenderedDone =
      found.state === "done"
      && found.renderedPresetIndex >= 0
      && found.cameraKey !== ""
      && found.cameraKey === cameraKeyOf(selected);
    const targetIndex = isRenderedDone
      ? found.renderedPresetIndex
      : Math.max(0, found.presetIndex);
    const space =
      targetIndex === found.presetIndex ? found : { ...found, presetIndex: targetIndex };
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    if (camera) {
      this.cameraByRoom[roomId] = camera;
    }
    const spaces =
      space === found
        ? this.data.spaces
        : this.data.spaces.map((item) => (item.roomId === roomId ? space : item));
    this.setData({
      spaces,
      active: space,
      activeRoomId: roomId,
      sceneData: this.structure ? toThreeSceneData(this.structure, roomId) : null,
      furniture: this.layout ? toThreeFurnitureItems(this.layout, roomId) : [],
      viewMode: "interior",
      viewerCamera: camera,
    });
    this.syncStage();
    if (space.thumbs.length === 0 && space.presets.length > 0) {
      void this.generateThumbs(roomId);
    }
  },

  onTapPreset(e: WechatMiniprogram.TouchEvent): void {
    const index = Number((e.currentTarget.dataset as { index: number }).index);
    const roomId = this.data.activeRoomId;
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    const preset = space?.presets[index];
    if (!space || !preset) {
      return;
    }
    this.cameraByRoom[roomId] = preset; // 恢复系统最佳机位并重置单指微调
    this.writeStoredCameras();
    // 选中机位平视预览;若正是已出图机位则 syncStage 回效果图
    this.setData({ viewMode: "interior", viewerCamera: preset });
    this.updateSpace(roomId, { presetIndex: index });
    // 从效果图(canvas display:none)切到 3D 预览:原生 canvas 恢复后按需重绘,主动补一帧
    wx.nextTick(() => {
      (this.selectComponent("#space-viewer") as unknown as SpaceViewer)?.renderFrame();
    });
  },

  handleCameraChange(e: WechatMiniprogram.CustomEvent<CameraPreset>): void {
    const roomId = this.data.activeRoomId;
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    if (!roomId || !space) {
      return;
    }
    if (!isSpaceCameraSafe(space, e.detail)) {
      const current = selectedCameraForSpace(space, this.cameraByRoom);
      this.setData({ viewerCamera: current });
      wx.showToast({ title: "视线被墙体、柱体或高家具遮挡", icon: "none" });
      return;
    }
    this.cameraByRoom[roomId] = e.detail; // 微调后的机位,提交渲染用
    this.writeStoredCameras();
    void this.refreshActiveThumb(roomId, e.detail);
  },

  // 微调视线后重截选中机位缩略图:缩略图=出图机位,不再停留在预设快照
  async refreshActiveThumb(roomId: string, camera: CameraPreset): Promise<void> {
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    if (!space || space.thumbs.length === 0) {
      return;
    }
    const viewer = this.selectComponent("#space-viewer") as unknown as SpaceViewer;
    if (!viewer) {
      return;
    }
    try {
      const thumb = await viewer.snapshotView(camera);
      const thumbs = space.thumbs.slice();
      thumbs[space.presetIndex] = thumb;
      this.updateSpace(roomId, { thumbs });
      viewer.renderFrame(); // 恢复当前选中机位画面
    } catch {
      // 截图失败:保留原缩略图,不影响机位生效
    }
  },

  // 机位持久化:按 plan 存 wx.Storage;读取校验在共享 lib(readStoredCameras)按
  // 后端口径执行(eye/target 在房内、间距 ≥300mm、视线不出房),陈旧机位弃用回预设
  writeStoredCameras(): void {
    if (!this.cameraCacheScope) {
      return;
    }
    writeStoredCameras(this.cameraCacheScope, this.cameraByRoom);
  },

  // 逐机位截图出缩略图;canvas 懒初始化未就绪时重试。
  // 展示效果图时 3D 被 wx:if 卸载,截图前临时挂上 viewer。
  async generateThumbs(roomId: string): Promise<void> {
    const presets = this.data.spaces.find((item) => item.roomId === roomId)?.presets ?? [];
    if (presets.length === 0 || !this.data.sceneData) {
      return;
    }
    const needForceViewer = !this.data.showViewer;
    if (needForceViewer) {
      this.setData({ showViewer: true, showImage: false });
      await waitMs(THUMB_RETRY_DELAY_MS);
    }
    for (let attempt = 0; attempt < THUMB_MAX_ATTEMPTS; attempt += 1) {
      const viewer = this.selectComponent("#space-viewer") as unknown as SpaceViewer;
      if (!viewer) {
        await waitMs(THUMB_RETRY_DELAY_MS);
        continue;
      }
      try {
        // 先等真实家具模型加载/回退完成再截:避免弱网下缩略图停留在临时体块
        await viewer.waitFurnitureSettled();
        const thumbs: string[] = [];
        const space = this.data.spaces.find((item) => item.roomId === roomId);
        for (let index = 0; index < presets.length; index += 1) {
          const camera =
            index === space?.presetIndex
              ? selectedCameraForSpace(space, this.cameraByRoom) ?? presets[index]
              : presets[index];
          thumbs.push(await viewer.snapshotView(camera));
        }
        this.updateSpace(roomId, { thumbs });
        viewer.renderFrame(); // 恢复当前选中机位画面
        if (needForceViewer) {
          this.syncStage(); // 截完按状态机恢复效果图/3D
        }
        return;
      } catch {
        await waitMs(THUMB_RETRY_DELAY_MS);
      }
    }
    if (needForceViewer) {
      this.syncStage();
    }
  },

  // 大图加载结果(定位「预览区空白」用,确认后移除)
  handleStageImageLoad(e: { detail: { width: number; height: number } }): void {
    console.log("[stage-image] load ok", e.detail.width, "x", e.detail.height,
      "url=", this.data.active?.imageUrl);
  },

  handleStageImageError(e: { detail: { errMsg: string } }): void {
    console.warn("[stage-image] load failed", e.detail.errMsg,
      "url=", this.data.active?.imageUrl);
    const roomId = this.data.activeRoomId;
    const remoteUrl = this.data.active?.imageUrl ?? "";
    if (!roomId) {
      return;
    }
    // 网络图失败时先尝试 downloadFile→本地临时路径再展示(绕过部分 <image> 直链异常)
    if (remoteUrl.startsWith("http://") || remoteUrl.startsWith("https://")) {
      void this.rematerializeStageImage(roomId, remoteUrl);
      return;
    }
    this.fallbackStageToViewer(roomId);
  },

  async rematerializeStageImage(roomId: string, remoteUrl: string): Promise<void> {
    try {
      const localPath = await downloadImageToTemp(remoteUrl);
      if (localPath && this.data.activeRoomId === roomId) {
        this.updateSpace(roomId, { imageUrl: localPath });
        return;
      }
    } catch (error) {
      console.warn("[stage-image] downloadFile failed", error);
    }
    this.fallbackStageToViewer(roomId);
    wx.showToast({ title: "效果图加载失败,已回退预览", icon: "none" });
  },

  fallbackStageToViewer(roomId: string): void {
    // 回退当前机位 3D 预览,保留 done 以便「重新渲染」
    this.updateSpace(roomId, { imageUrl: "" });
    this.setData({ viewMode: "interior" });
    this.syncStage();
  },

  handleTapRender(): void {
    const space = this.data.active;
    if (!space || space.state === "rendering") {
      return;
    }
    if (this.data.spaces.some((item) => item.state === "rendering")) {
      wx.showToast({ title: "请等当前空间渲染完成", icon: "none" });
      return;
    }
    if (this.isSameJobRetry(space)) {
      void this.renderSpace(space.roomId);
      return;
    }
    if (space.state !== "failed" && this.data.quota?.remaining === 0) {
      wx.showToast({ title: "今日空间渲染次数已用完", icon: "none" });
      return;
    }
    void this.confirmAndRenderSpace(space);
  },

  isSameJobRetry(space: SpaceItem): boolean {
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    return Boolean(
      space.state === "failed"
      && space.jobId
      && space.sceneId
      && space.cameraKey === cameraKeyOf(camera),
    );
  },

  async confirmAndRenderSpace(space: SpaceItem): Promise<void> {
    const quotaText = this.data.quota
      ? `今日剩余 ${this.data.quota.remaining}/${this.data.quota.daily_limit} 次。`
      : "";
    const failureText = space.state === "failed"
      ? "系统会先尝试返还上次失败任务的额度。"
      : "";
    const confirmed = await showRenderChargeConfirm(
      `渲染「${space.label}」的新空间或新视角将扣 1 次。${quotaText}${failureText}`,
    );
    if (confirmed) {
      await this.renderSpace(space.roomId);
    }
  },

  applyQuota(quota: QuotaSummary): void {
    this.setData({ quota });
    this.syncStage();
  },

  async refreshQuota(): Promise<void> {
    try {
      this.applyQuota(await getTodayQuota());
    } catch {
      // 额度刷新失败不影响已进入队列的任务；下次新建仍由后端做最终校验
    }
  },

  async renderSpace(roomId: string): Promise<void> {
    const plan = this.plan;
    const style = this.style;
    if (!plan || !style) {
      return;
    }
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    if (!space) {
      return;
    }
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    if (!isSpaceCameraSafe(space, camera)) {
      wx.showToast({ title: "该空间暂无安全视角，请先调整家具布局", icon: "none" });
      return;
    }
    const key = cameraKeyOf(camera);
    let selectedViewport = space.viewportContract
      ? viewportForCamera(space.viewportContract, camera)
      : null;
    if (selectedViewport) {
      try {
        const viewer = this.selectComponent("#space-viewer") as unknown as SpaceViewer;
        if (viewer) {
          await viewer.waitFurnitureSettled(2500);
          const previewPath = await viewer.snapshotView(camera);
          const previewHash = await localPreviewHash(previewPath);
          selectedViewport = {
            ...selectedViewport,
            preview_asset_id: `client-preview:${previewHash}`,
            preview_content_hash: previewHash,
          };
        }
      } catch {
        // 预览指纹缺失不阻断渲染；相机/画幅合同仍完整冻结。
      }
    }
    const presetIndex = space.presetIndex;
    const prevState = space.state;
    const prevJobId = space.jobId;
    const prevSceneId = space.sceneId;
    const prevCameraKey = space.cameraKey;
    // 出图中保持平视;完成后大图落到效果图
    this.setData({ viewMode: "interior" });
    // 记录出图机位:完成后 presetIndex===renderedPresetIndex → 大图展示效果图
    this.updateSpace(roomId, {
      state: "rendering",
      imageUrl: "",
      renderedPresetIndex: presetIndex,
      cameraKey: key,
    });
    this.startProgress();
    try {
      // 失败且机位未变:优先同 job 重试(不扣新额度);机位变了或不可重试 → 冲正后新建
      if (
        prevState === "failed"
        && prevJobId
        && prevSceneId
        && prevCameraKey === key
      ) {
        try {
          const retried = await retryRenderScene(prevJobId, prevSceneId);
          this.updateSpace(roomId, {
            jobId: retried.id,
            sceneId: prevSceneId,
            cameraKey: key,
          });
          this.pollSpace(roomId, retried.id);
          return;
        } catch {
          // 重试上限/不可重试:尽量冲正后再走新建
          try {
            this.applyQuota(await reverseRenderJobQuota(prevJobId));
          } catch {
            // 用户责任等不可冲正:仍允许新建(有额度则扣,无额度由 create 报错)
          }
          const retryFallbackConfirmed = await showRenderChargeConfirm(
            `「${space.label}」原任务已无法继续重试，新建任务将扣 1 次空间渲染额度。`,
          );
          if (!retryFallbackConfirmed) {
            this.stopProgress();
            this.updateSpace(roomId, { state: "failed" });
            return;
          }
        }
      } else if (prevState === "failed" && prevJobId) {
        try {
          this.applyQuota(await reverseRenderJobQuota(prevJobId));
        } catch {
          // ignore
        }
      }

      const job = await createRenderJob(
        {
          plan_id: plan.plan_id,
          style_template_id: style.id,
          structure_snapshot_id: this.data.snapshotId,
          structure_room_ids: [roomId],
          room_name_overrides: getSelectedRoomNameOverrides(),
          // 所见即所得:当前安全机位必须显式提交，禁止退回不含家具约束的默认构图。
          room_cameras: [{
            room_id: roomId,
            eye_x_mm: camera.eyeXMm,
            eye_y_mm: camera.eyeYMm,
            target_x_mm: camera.targetXMm,
            target_y_mm: camera.targetYMm,
            ...(selectedViewport
              ? {
                camera_preset_id: selectedViewport.camera_preset_id,
                camera_hash: selectedViewport.camera_hash,
                viewport_contract_version: selectedViewport.version,
                preview_asset_id: selectedViewport.preview_asset_id ?? undefined,
                preview_content_hash: selectedViewport.preview_content_hash ?? undefined,
              }
              : {}),
          }],
        },
        { idempotencyKey: createIdempotencyKey(`render-space-${roomId}-${Date.now()}`) },
      );
      const scene = (job.scenes ?? []).find((item) => item.structure_room_id === roomId);
      this.updateSpace(roomId, {
        jobId: job.id,
        sceneId: scene?.id ?? "",
        cameraKey: key,
      });
      this.pollSpace(roomId, job.id);
      void this.refreshQuota();
    } catch (error) {
      this.stopProgress();
      this.updateSpace(roomId, { state: "failed" });
      void this.refreshQuota();
      wx.showToast({ title: getErrorMessage(error, "渲染发起失败"), icon: "none" });
    }
  },

  // 模拟进度(轮询只有状态无百分比):先快后慢逼近 95%,完成时冲满
  startProgress(): void {
    this.stopProgress();
    this.setData({ renderProgress: 4 });
    this.progressTimer = setInterval(() => {
      const current = this.data.renderProgress;
      const next = Math.min(95, current + Math.max(1, Math.round((95 - current) * 0.06)));
      if (next !== current) {
        this.setData({ renderProgress: next });
      }
    }, 900);
  },

  stopProgress(): void {
    if (this.progressTimer !== null) {
      clearInterval(this.progressTimer);
      this.progressTimer = null;
    }
  },

  pollSpace(roomId: string, jobId: string): void {
    this.stopPolling();
    const tick = async (): Promise<void> => {
      let job: RenderJobResult;
      try {
        job = await getRenderJob(jobId);
      } catch {
        return; // 网络波动,下次轮询重试
      }
      const scene = (job.scenes ?? []).find((item) => item.structure_room_id === roomId);
      const sceneId = scene?.id ?? "";
      if (isRenderJobResultReady(job.status)) {
        this.stopPolling();
        this.stopProgress();
        this.setData({ renderProgress: 100, viewMode: "interior" });
        const url = sceneImageUrl(scene);
        const space = this.data.spaces.find((item) => item.roomId === roomId);
        const renderedPresetIndex = space?.presetIndex ?? 0;
        if (!url) {
          this.updateSpace(roomId, { state: "failed", jobId, sceneId });
          return;
        }
        this.updateSpace(roomId, {
          state: "done",
          imageUrl: url,
          jobId,
          sceneId,
          renderedPresetIndex,
        });
      } else if (isRenderJobFailed(job.status)) {
        this.stopPolling();
        this.stopProgress();
        this.updateSpace(roomId, { state: "failed", jobId, sceneId });
      }
    };
    void tick();
    this.pollingTimer = setInterval(() => void tick(), env.pollingIntervalMs);
  },

  updateSpace(roomId: string, patch: Partial<SpaceItem>): void {
    const spaces = this.data.spaces.map((item) =>
      item.roomId === roomId ? { ...item, ...patch } : item,
    );
    const active =
      this.data.activeRoomId === roomId && this.data.active
        ? { ...this.data.active, ...patch }
        : this.data.active;
    this.setData({ spaces, active });
    this.syncStage();
  },

  // 大图区状态机:效果图(已出图 && 选中的正是出图机位)| 渲染中冻结帧+进度条 |
  // live 3D 预览(其余:未渲/失败/已出图但切到别的机位)。点机位即切视图,由此派生。
  syncStage(): void {
    const active = this.data.active;
    const isRendering = active?.state === "rendering";
    const quotaExhausted = this.data.quota?.remaining === 0;
    const quotaBlocksNewJob = Boolean(
      active
      && quotaExhausted
      && active.state !== "failed"
      && !this.isSameJobRetry(active),
    );
    const showImage = Boolean(
      active
        && active.state === "done"
        && active.imageUrl
        && this.data.viewMode === "interior"
        && active.cameraKey !== ""
        && active.cameraKey === cameraKeyOf(selectedCameraForSpace(active, this.cameraByRoom)),
    );
    // 渲染中走冻结帧块,live canvas 隐藏(否则原生 canvas 盖住冻结帧+进度条)
    const hasSafeCamera = Boolean(
      active && isSpaceCameraSafe(active, selectedCameraForSpace(active, this.cameraByRoom)),
    );
    const showViewer = Boolean(active && this.data.sceneData && !showImage && !isRendering);
    const presetViews: PresetView[] = (active?.presets ?? []).map((_, index) => ({
      id: String(index),
      thumb: active?.thumbs[index] ?? "",
    }));
    const selectedCamera = active
      ? selectedCameraForSpace(active, this.cameraByRoom)
      : null;
    const selectedViewport = active?.viewportContract && selectedCamera
      ? viewportForCamera(active.viewportContract, selectedCamera)
      : null;
    this.setData({
      showViewer,
      showImage,
      presetViews,
      viewerFovHorizontalDeg: selectedViewport?.fov_horizontal_deg ?? 0,
      viewerNearMm: selectedViewport?.near_mm ?? 50,
      viewerFarMm: selectedViewport?.far_mm ?? 50000,
      cameraSelectionHint: cameraSelectionHint(
        active?.cameraSelectionReasonCode,
      ),
      renderDisabled:
        !active || !hasSafeCamera || active.state === "rendering" || quotaBlocksNewJob,
      renderButtonText:
        !hasSafeCamera
          ? "暂无安全视角"
          : quotaBlocksNewJob
          ? "今日次数已用完"
          : active?.state === "rendering"
          ? "渲染中…"
          : active?.state === "failed"
            ? "重新渲染"
            : active?.state === "done"
              ? active.cameraKey === cameraKeyOf(
                  selectedCameraForSpace(active, this.cameraByRoom),
                )
                ? "重新渲染" // 停在出图机位:重出这张
                : "渲染该视角" // 切到了别的机位:出这个新视角
              : "渲染该空间",
    });
  },

  stopPolling(): void {
    if (this.pollingTimer !== null) {
      clearInterval(this.pollingTimer);
      this.pollingTimer = null;
    }
  },
});
