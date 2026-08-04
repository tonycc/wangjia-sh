// 逐空间渲染效果页：用户在3D空间中水平旋转，当前安全相机经 room_cameras
// 直达后端并冻结。系统不生成、评分或替换“最佳视角”。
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
import type { UserCamera } from "../../lib/floorplan/camera-navigation";
import type { SpaceCore, SpaceState } from "../../lib/render-space/index";
import {
  buildSpaceCores,
  cameraStorageScope,
  cameraFromSceneParams,
  cameraKeyOf,
  downloadImageToTemp,
  isSpaceCameraSafe,
  readStoredCameras,
  sceneImageUrl,
  selectedCameraForSpace,
  showRenderChargeConfirm,
  withTimeout,
  writeStoredCameras,
  type RenderJobResult,
} from "../../lib/render-space/index";
import type { ThreeFurnitureItem, ThreeSceneData } from "../../lib/floorplan/three-scene";
import { toThreeFurnitureItems, toThreeSceneData } from "../../lib/floorplan/three-scene";
const USER_CAMERA_EYE_HEIGHT_MM = 1600;
const USER_CAMERA_TARGET_HEIGHT_MM = 1000;
const THUMBNAIL_SNAPSHOT_TIMEOUT_MS = 5000;

interface SpaceItem extends SpaceCore {
  state: SpaceState;
  imageUrl: string;
  defaultThumbnailUrl: string;
  shortLabel: string;
  // 失败重试/冲正:绑定最近一次该空间任务与出图机位指纹
  jobId: string;
  sceneId: string;
  cameraKey: string;
}

interface SnapshotViewerInstance {
  snapshotView(camera?: UserCamera): Promise<string>;
  waitFurnitureSettled(timeoutMs?: number): Promise<void>;
}

Page({
  data: {
    loading: true,
    errorText: "",
    snapshotId: "",
    spaces: [] as SpaceItem[],
    active: null as SpaceItem | null,
    activeRoomId: "",
    statusBarHeight: 44,
    navPaddingRight: 16,
    sceneData: null as ThreeSceneData | null,
    furniture: [] as ThreeFurnitureItem[],
    viewerCamera: null as UserCamera | null,
    viewerEyeHeightMm: USER_CAMERA_EYE_HEIGHT_MM,
    viewerTargetHeightMm: USER_CAMERA_TARGET_HEIGHT_MM,
    viewerNearMm: 50,
    viewerFarMm: 50000,
    thumbnailBatchActive: false,
    showViewer: false,
    showImage: false,
    showEmptyStage: false,
    canShowResult: false,
    viewingThreeD: true,
    currentViewCameraSafe: false,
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
  thumbnailGeneration: 0,
  // 每空间最后一个安全机位；360°浏览中的不安全方向不写入，禁止误提交旧方向。
  cameraByRoom: {} as Record<string, UserCamera>,

  onLoad(query: Record<string, string | undefined>): void {
    const windowInfo = wx.getWindowInfo();
    const { statusBarHeight, windowWidth } = windowInfo;
    const menu = wx.getMenuButtonBoundingClientRect();
    const snapshotId = (query.snapshotId && decodeURIComponent(query.snapshotId)) || "";
    const plan = getSelectedPlan();
    const style = getSelectedStyleTemplate();
    this.setData({
      navPaddingRight: windowWidth - menu.left + 16,
      statusBarHeight,
    });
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
    this.thumbnailGeneration += 1;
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
        defaultThumbnailUrl: "",
        shortLabel: core.label.charAt(0) || "图",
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
      await this.generateDefaultThumbnails(spaces);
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

  // 已完成任务恢复到空间：效果图只与当时提交的用户相机指纹绑定。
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
    }
    this.updateSpace(space.roomId, patch);
  },

  onTapSpace(e: WechatMiniprogram.TouchEvent): void {
    if (this.data.thumbnailBatchActive) {
      return;
    }
    const roomId = String((e.currentTarget.dataset as { roomId: string }).roomId);
    this.selectSpace(roomId);
  },

  selectSpace(roomId: string): void {
    const found = this.data.spaces.find((item) => item.roomId === roomId);
    if (!found) {
      return;
    }
    const space = found;
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    const currentViewCameraSafe = isSpaceCameraSafe(space, camera);
    if (camera) {
      this.cameraByRoom[roomId] = camera;
    }
    this.setData({
      active: space,
      activeRoomId: roomId,
      sceneData: this.structure ? toThreeSceneData(this.structure, roomId) : null,
      furniture: this.layout ? toThreeFurnitureItems(this.layout, roomId) : [],
      viewerCamera: camera,
      viewingThreeD: !(space.state === "done" && Boolean(space.imageUrl)),
      currentViewCameraSafe,
    });
    this.syncStage();
  },

  handleCameraChange(e: WechatMiniprogram.CustomEvent<UserCamera>): void {
    const roomId = this.data.activeRoomId;
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    if (!roomId || !space) {
      return;
    }
    // 浏览允许转满 360°；不安全方向只保留在组件的当前观察状态，
    // 不覆盖最后安全相机，避免渲染误提交为另一个方向。
    const isSafe = isSpaceCameraSafe(space, e.detail);
    this.setData({ currentViewCameraSafe: isSafe });
    if (!isSafe) {
      this.syncStage();
      return;
    }
    this.cameraByRoom[roomId] = e.detail;
    this.setData({ viewerCamera: e.detail });
    this.writeStoredCameras();
    this.syncStage();
  },

  // 用户相机按结构/布局版本持久化；结构变化后旧值不会复用。
  writeStoredCameras(): void {
    if (!this.cameraCacheScope) {
      return;
    }
    writeStoredCameras(this.cameraCacheScope, this.cameraByRoom);
  },

  // 真机对同页第二个 WebGL 上下文支持不稳定。复用主预览组件串行生成每个空间的
  // 推荐初始机位截图，并用遮罩隐藏切房过程；完成后恢复用户原空间与视角。
  async generateDefaultThumbnails(spaces: SpaceItem[]): Promise<void> {
    const structure = this.structure;
    const layout = this.layout;
    if (!structure || !layout) {
      return;
    }
    const generation = this.thumbnailGeneration + 1;
    this.thumbnailGeneration = generation;
    const candidates = spaces.filter((space) => Boolean(space.initialCamera));
    const restoreRoomId = this.data.activeRoomId || spaces[0]?.roomId || "";
    const restoreViewingThreeD = this.data.viewingThreeD;
    this.setData({ thumbnailBatchActive: true, viewingThreeD: true });
    this.syncStage();
    try {
      for (const space of candidates) {
        if (this.thumbnailGeneration !== generation) {
          return;
        }
        const camera = space.initialCamera;
        if (!camera) {
          continue;
        }
        await new Promise<void>((resolve) => {
          this.setData({
            sceneData: toThreeSceneData(structure, space.roomId),
            furniture: toThreeFurnitureItems(layout, space.roomId),
            viewerCamera: camera,
          }, resolve);
        });
        // 主组件 observer 会重建本空间模型；等待本代 GLB settle 后截取默认机位。
        await new Promise<void>((resolve) => wx.nextTick(resolve));
        await new Promise<void>((resolve) => setTimeout(resolve, 80));
        try {
          const thumbnailUrl = await this.snapshotDefaultView(camera, generation);
          if (!thumbnailUrl || this.thumbnailGeneration !== generation) {
            continue;
          }
          const current = this.data.spaces.find((item) => item.roomId === space.roomId);
          if (!current || current.defaultThumbnailUrl) {
            continue;
          }
          this.setData({
            spaces: this.data.spaces.map((item) =>
              item.roomId === space.roomId
                ? { ...item, defaultThumbnailUrl: thumbnailUrl }
                : item,
            ),
          });
        } catch (error) {
          // 单空间截图失败保留文字占位，继续生成其他空间，不阻断出图主流程。
          console.warn(`[render-space] 默认视角缩略图生成失败: ${space.roomId}`, error);
        }
      }
    } finally {
      if (this.thumbnailGeneration === generation) {
        const restoreSpace = this.data.spaces.find(
          (item) => item.roomId === restoreRoomId,
        );
        this.setData({
          thumbnailBatchActive: false,
          viewingThreeD: restoreViewingThreeD,
          sceneData: restoreSpace
            ? toThreeSceneData(structure, restoreSpace.roomId)
            : null,
          furniture: restoreSpace
            ? toThreeFurnitureItems(layout, restoreSpace.roomId)
            : [],
          viewerCamera: restoreSpace
            ? selectedCameraForSpace(restoreSpace, this.cameraByRoom)
            : null,
        });
        this.syncStage();
      }
    }
  },

  async snapshotDefaultView(
    camera: UserCamera,
    generation: number,
  ): Promise<string> {
    // 首次 WebGL 初始化可能要等待画布完成布局；只重试“尚未就绪”，不无限阻塞。
    let lastError: unknown = new Error("3D 缩略图组件未就绪");
    for (let attempt = 0; attempt < 10; attempt += 1) {
      if (this.thumbnailGeneration !== generation) {
        return "";
      }
      const viewer = this.selectComponent("#space-viewer") as unknown as
        | SnapshotViewerInstance
        | null;
      if (viewer) {
        try {
          await viewer.waitFurnitureSettled(8000);
          if (this.thumbnailGeneration !== generation) {
            return "";
          }
          const thumbnailUrl = await withTimeout(
            viewer.snapshotView(camera),
            THUMBNAIL_SNAPSHOT_TIMEOUT_MS,
            "3D 默认机位缩略图导出超时",
          );
          return thumbnailUrl;
        } catch (error) {
          lastError = error;
        }
      }
      await new Promise<void>((resolve) => setTimeout(resolve, 80));
    }
    throw lastError;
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
    this.setData({ viewingThreeD: true });
    this.syncStage();
  },

  handleBack(): void {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack();
      return;
    }
    wx.reLaunch({ url: "/pages/home/index" });
  },

  handleToggleView(): void {
    if (!this.data.canShowResult) {
      return;
    }
    this.setData({
      viewingThreeD: !this.data.viewingThreeD,
      currentViewCameraSafe: true,
    });
    this.syncStage();
  },

  handleTapRender(): void {
    if (this.data.thumbnailBatchActive) {
      return;
    }
    const space = this.data.active;
    if (!space || space.state === "rendering") {
      return;
    }
    if (!this.data.currentViewCameraSafe) {
      wx.showToast({ title: "请旋转到可渲染方向", icon: "none" });
      return;
    }
    if (this.data.renderDisabled) {
      if (this.data.quota?.remaining === 0) {
        wx.showToast({ title: "今日空间渲染次数已用完", icon: "none" });
      }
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
    if (
      roomId === this.data.activeRoomId
      && !this.data.currentViewCameraSafe
    ) {
      wx.showToast({ title: "当前方向不可渲染，请继续旋转", icon: "none" });
      return;
    }
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    if (!isSpaceCameraSafe(space, camera)) {
      wx.showToast({ title: "该空间暂无安全视角，请先调整家具布局", icon: "none" });
      return;
    }
    const key = cameraKeyOf(camera);
    const prevState = space.state;
    const prevJobId = space.jobId;
    const prevSceneId = space.sceneId;
    const prevCameraKey = space.cameraKey;
    // 出图中保持平视;完成后大图落到效果图
    this.updateSpace(roomId, {
      state: "rendering",
      imageUrl: "",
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
            eye_height_mm: USER_CAMERA_EYE_HEIGHT_MM,
            target_height_mm: USER_CAMERA_TARGET_HEIGHT_MM,
            fov_horizontal_deg: camera.fovHorizontalDeg,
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
        this.setData({
          renderProgress: 100,
          viewingThreeD: false,
          currentViewCameraSafe: true,
        });
        const url = sceneImageUrl(scene);
        if (!url) {
          this.updateSpace(roomId, { state: "failed", jobId, sceneId });
          return;
        }
        this.updateSpace(roomId, {
          state: "done",
          imageUrl: url,
          jobId,
          sceneId,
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
        ? spaces.find((item) => item.roomId === roomId) ?? this.data.active
        : this.data.active;
    this.setData({ spaces, active });
    this.syncStage();
  },

  // 大图区状态机：效果图（已出图且仍是对应相机）| 渲染中进度 | live 3D 预览。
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
    const selectedCamera = active
      ? selectedCameraForSpace(active, this.cameraByRoom)
      : null;
    const canShowResult = Boolean(
      active
        && active.state === "done"
        && active.imageUrl
        && active.cameraKey !== ""
        && active.cameraKey === cameraKeyOf(selectedCamera),
    );
    const showImage = canShowResult
      && !this.data.viewingThreeD
      && !this.data.thumbnailBatchActive;
    // 渲染中走冻结帧块,live canvas 隐藏(否则原生 canvas 盖住冻结帧+进度条)
    const hasSafeCamera = Boolean(
      active
      && this.data.currentViewCameraSafe
      && isSpaceCameraSafe(active, selectedCamera),
    );
    const showViewer = Boolean(
      this.data.thumbnailBatchActive
      || (
        active
        && selectedCamera
        && this.data.sceneData
        && !showImage
        && !isRendering
      ),
    );
    const showEmptyStage = Boolean(
      active
      && !selectedCamera
      && this.data.sceneData
      && !showImage
      && !isRendering,
    );
    this.setData({
      showViewer,
      showImage,
      showEmptyStage,
      canShowResult,
      viewerEyeHeightMm: USER_CAMERA_EYE_HEIGHT_MM,
      viewerTargetHeightMm: USER_CAMERA_TARGET_HEIGHT_MM,
      renderDisabled:
        this.data.thumbnailBatchActive
        || !active
        || !hasSafeCamera
        || active.state === "rendering"
        || quotaBlocksNewJob,
      renderButtonText:
        !selectedCamera
          ? "暂无安全视角"
          : !hasSafeCamera
            ? "换个方向后渲染"
          : active?.state === "rendering"
          ? "渲染中…"
          : quotaBlocksNewJob
          ? "今日次数已用完"
          : active?.state === "failed"
            ? "重新渲染"
          : active?.state === "done"
            ? active.cameraKey === cameraKeyOf(
                selectedCameraForSpace(active, this.cameraByRoom),
              )
              ? "重新渲染"
              : "渲染当前视角"
            : "渲染当前视角",
    });
  },

  stopPolling(): void {
    if (this.pollingTimer !== null) {
      clearInterval(this.pollingTimer);
      this.pollingTimer = null;
    }
  },
});
