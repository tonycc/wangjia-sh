// 效果图页 2D 平面选版(双轨新链路):选空间 → 2D 户型平面 + 最佳机位标记
// (朝向线+视野扇形) → 拖拽微调视角 → 渲染,机位经 room_cameras 直达后端(与 3D 版同契约) →
// 内联轮询 → 效果图。结果身份用相机指纹(isResultEligible),viewMode 由用户操作控制。
// 运营端 feature_flags.render_space_plan_enabled 决定进入本页还是 3D 版(render-space)。
import type {
  FloorPlanSearchResult,
  QuotaSummary,
  StyleTemplate,
  StructureSnapshot,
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
import {
  describeCameraPreset,
  filterRoomDoorMidpoints,
  type CameraDescription,
} from "../../lib/floorplan/camera-presets";
import type { Point2D } from "../../lib/floorplan/geometry";
import type {
  CameraOverlayInput,
  ConfirmRoom,
  PlanCameraMarker,
  PlanDimension,
  PlanElement,
  PlanFurniture,
  PlanLine,
  PlanOpening,
} from "../../lib/floorplan/plan-view";
import {
  getSnapshotStageScale,
  toCameraOverlay,
  toConfirmStructure,
  toDoorOpeningPoints,
  toFurnitureOverlay,
} from "../../lib/floorplan/plan-view";
import type {
  RenderedCameraKind,
  SpaceCore,
  SpaceState,
  StructureLayoutResult,
} from "../../lib/render-space/index";
import { viewportForCamera } from "../../lib/floorplan/viewport-contract";
import {
  buildSpaceCores,
  cameraSelectionHint,
  cameraStorageScope,
  cameraFromSceneParams,
  cameraKeyOf,
  downloadImageToTemp,
  isResultEligible,
  isSpaceCameraSafe,
  readStoredCameras,
  sceneImageUrl,
  showRenderChargeConfirm,
  selectedCameraForSpace,
  trackRenderSpaceEvent,
  writeStoredCameras,
  type RenderJobResult,
} from "../../lib/render-space/index";

interface SpaceItem extends SpaceCore {
  state: SpaceState;
  imageUrl: string;
  presetIndex: number; // 当前选中标记下标(-1=自定义视角,不在预设中)
  cameraDescriptions: CameraDescription[]; // 预设机位描述缓存(与 presets 对齐;微调态不缓存)
  renderedCamera: CameraPreset | null; // 出图机位(含微调值);default 时为 null
  renderedCameraKind: RenderedCameraKind;
  renderedPresetIndex: number; // 非负表示系统最佳视角，不参与身份判断
  cameraKey: string; // = cameraKeyOf(renderedCamera),恢复/重试链路沿用
  jobId: string;
  sceneId: string;
}

type CameraTapDetail = {
  id: string;
  role: "preset" | "selected" | "rendered";
  presetIndex: number | null;
};

type CameraDragDetail = {
  id: string;
  role: string;
  handle: "eye" | "target";
  phase: "start" | "move" | "end";
  stageDx: number;
  stageDy: number;
};

// 拖朝向线 = target 平移后重新投影回以 eye 为圆心、原半径的圆上(旋转语义)
function applyCameraDelta(
  base: CameraPreset,
  handle: "eye" | "target",
  worldDxMm: number,
  worldDyMm: number,
): CameraPreset {
  if (handle === "eye") {
    return {
      ...base,
      eyeXMm: base.eyeXMm + worldDxMm,
      eyeYMm: base.eyeYMm + worldDyMm,
    };
  }
  const rawX = base.targetXMm + worldDxMm;
  const rawY = base.targetYMm + worldDyMm;
  const radius =
    Math.hypot(base.targetXMm - base.eyeXMm, base.targetYMm - base.eyeYMm) || 1;
  const angle = Math.atan2(rawY - base.eyeYMm, rawX - base.eyeXMm);
  return {
    ...base,
    targetXMm: base.eyeXMm + radius * Math.cos(angle),
    targetYMm: base.eyeYMm + radius * Math.sin(angle),
  };
}

// 松手吸附:朝向角对齐到最近 5°(半径不变)
function snapCameraAngle(camera: CameraPreset): CameraPreset {
  const radius =
    Math.hypot(camera.targetXMm - camera.eyeXMm, camera.targetYMm - camera.eyeYMm) || 1;
  const angle = Math.atan2(camera.targetYMm - camera.eyeYMm, camera.targetXMm - camera.eyeXMm);
  const step = (5 * Math.PI) / 180;
  const snapped = Math.round(angle / step) * step;
  return {
    ...camera,
    targetXMm: camera.eyeXMm + radius * Math.cos(snapped),
    targetYMm: camera.eyeYMm + radius * Math.sin(snapped),
  };
}

Page({
  data: {
    loading: true,
    errorText: "",
    snapshotId: "",
    spaces: [] as SpaceItem[],
    active: null as SpaceItem | null,
    activeRoomId: "",
    viewMode: "plan" as "plan" | "result",
    showResult: false,
    resultBadge: "",
    // plan-viewer-2d 图层(聚焦单空间)
    planRooms: [] as ConfirmRoom[],
    planWalls: [] as PlanLine[],
    planOpenings: [] as PlanOpening[],
    planElements: [] as PlanElement[],
    planDimensions: [] as PlanDimension[],
    planFurniture: [] as PlanFurniture[],
    cameraMarkers: [] as PlanCameraMarker[],
    cameraInteraction: "tap" as "tap" | "adjust",
    hasPresets: false,
    cameraSelectionHint: "系统最佳视角",
    infoTitle: "",
    infoDesc: "",
    quota: null as QuotaSummary | null,
    renderDisabled: true,
    renderButtonText: "渲染该空间",
    renderProgress: 0,
  },

  plan: null as FloorPlanSearchResult | null,
  style: null as StyleTemplate | null,
  structure: null as StructureSnapshot | null,
  layout: null as StructureLayoutResult | null,
  doorPoints: [] as Point2D[][],
  pollingTimer: null as number | null,
  progressTimer: null as number | null,
  cameraByRoom: {} as Record<string, CameraPreset>,
  cameraCacheScope: "",
  dragBaseCamera: null as CameraPreset | null,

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
    trackRenderSpaceEvent("render_space_exposure", { page_version: "plan" });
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
      // 严格复用 URL snapshotId:布局覆盖与 2D 几何同源,禁止再 create 新快照导致出图脱节
      const [layout, structure, quota] = await Promise.all([
        getStructureLayout(this.data.snapshotId),
        getStructureSnapshot(this.data.snapshotId),
        getTodayQuota().catch(() => null),
      ]);
      this.layout = layout;
      this.structure = structure;
      this.doorPoints = toDoorOpeningPoints(structure);
      this.cameraCacheScope = cameraStorageScope(plan.plan_id, layout);
      const spaces: SpaceItem[] = buildSpaceCores(layout, structure).map((core) => {
        const doorMidpoints = filterRoomDoorMidpoints(this.doorPoints, core.worldPolygon);
        return {
          ...core,
          state: "idle" as SpaceState,
          imageUrl: "",
          presetIndex: 0,
          cameraDescriptions: core.presets.map((preset, index) =>
            describeCameraPreset({
              camera: preset,
              presetIndex: index,
              furniture: core.furniturePoints,
              roomPolygon: core.worldPolygon,
              doorMidpoints,
            }),
          ),
          renderedCamera: null,
          renderedCameraKind: "default" as RenderedCameraKind,
          renderedPresetIndex: -1,
          cameraKey: "",
          jobId: "",
          sceneId: "",
        };
      });
      if (spaces.length === 0) {
        this.setData({ loading: false, errorText: "没有可渲染的空间" });
        return;
      }
      this.cameraByRoom = readStoredCameras(this.cameraCacheScope, spaces);
      this.setData({ loading: false, spaces, quota });
      this.selectSpace(spaces[0].roomId);
      await this.restoreRenderStates(plan.plan_id);
    } catch (error) {
      this.setData({ loading: false, errorText: getErrorMessage(error, "空间列表加载失败") });
    }
  },

  onTapSpace(e: WechatMiniprogram.TouchEvent): void {
    const roomId = String((e.currentTarget.dataset as { roomId: string }).roomId);
    this.selectSpace(roomId);
  },

  selectSpace(roomId: string): void {
    const space = this.data.spaces.find((item) => item.roomId === roomId);
    if (!space) {
      return;
    }
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    if (isSpaceCameraSafe(space, camera)) {
      this.cameraByRoom[roomId] = camera;
    }
    // viewMode 初始化:结果可展示(指纹相等或默认构图) → result,否则 plan;
    // cameraByRoom 保留用户未渲染的当前选择,切空间不重置为出图机位
    const eligible = isResultEligible(space, this.cameraByRoom[roomId]);
    this.setData({
      active: space,
      activeRoomId: roomId,
      viewMode: eligible ? "result" : "plan",
    });
    this.rebuildPlan(space);
    this.syncStage();
  },

  // 重建 2D 平面图层 + 机位标记(切空间/机位变化/拖拽时调用)
  rebuildPlan(space: SpaceItem): void {
    if (!this.structure || !this.layout) {
      return;
    }
    const confirm = toConfirmStructure(this.structure, space.roomId);
    this.setData({
      planRooms: confirm.rooms,
      planWalls: confirm.wallSegments,
      planOpenings: confirm.openingSegments,
      planElements: confirm.structureElements,
      planDimensions: confirm.dimensions,
      planFurniture: toFurnitureOverlay(this.structure, this.layout, [], space.roomId),
    });
    this.rebuildCameraMarkers(space);
  },

  // 装配机位标记:预设(选中项带当前相机,含微调)+ 出图机位(指纹相等时合并徽标)
  rebuildCameraMarkers(space: SpaceItem): void {
    if (!this.structure) {
      return;
    }
    const roomId = space.roomId;
    const selected = selectedCameraForSpace(space, this.cameraByRoom);
    const inputs: CameraOverlayInput[] = [];
    let selectedInput: CameraOverlayInput | null = null;
    space.presets.forEach((preset, index) => {
      const isSelected = index === space.presetIndex;
      const input: CameraOverlayInput = {
        id: `preset-${index}`,
        camera: isSelected && selected ? selected : preset,
        role: isSelected ? "selected" : "preset",
        presetIndex: index,
        interactive: true,
      };
      if (isSelected) {
        selectedInput = input;
      }
      inputs.push(input);
    });
    // 自定义视角(微调后相机不在预设中):追加无编号选中标记
    if (!selectedInput && selected && space.presets.length > 0) {
      selectedInput = {
        id: "selected-custom",
        camera: selected,
        role: "selected",
        presetIndex: null,
        interactive: true,
      };
      inputs.push(selectedInput);
    }
    // 去重:出图机位与选中指纹相等 → 选中标记加"已出图"徽标;不等 → 独立空心标记
    if (space.state === "done" && space.renderedCamera) {
      const renderedKey = cameraKeyOf(space.renderedCamera);
      if (renderedKey && renderedKey === cameraKeyOf(selected) && selectedInput) {
        (selectedInput as CameraOverlayInput).badge = true;
      } else {
        inputs.push({
          id: "rendered",
          camera: space.renderedCamera,
          role: "rendered",
          presetIndex: space.renderedPresetIndex >= 0 ? space.renderedPresetIndex : null,
          interactive: false,
        });
      }
    }
    this.setData({
      cameraMarkers: toCameraOverlay(this.structure, inputs, space.worldPolygon, roomId),
      cameraInteraction: space.presets.length > 0 ? "adjust" : "tap",
      hasPresets: space.presets.length > 0,
      cameraSelectionHint: cameraSelectionHint(space.cameraSelectionReasonCode),
    });
    this.syncInfo(space);
  },

  // 视角信息卡:预设描述用缓存;微调态临时生成"自定义视角"描述,不缓存
  syncInfo(space: SpaceItem): void {
    if (space.presets.length === 0) {
      this.setData({
        infoTitle: "系统默认构图",
        infoDesc: "由服务端自动选择机位,出图以实际效果为准",
      });
      return;
    }
    const selected = selectedCameraForSpace(space, this.cameraByRoom);
    const preset = space.presets[space.presetIndex];
    const isCustom =
      selected && preset && cameraKeyOf(selected) !== cameraKeyOf(preset);
    if (isCustom) {
      const description = describeCameraPreset({
        camera: selected,
        presetIndex: -1,
        furniture: space.furniturePoints,
        roomPolygon: space.worldPolygon,
        doorMidpoints: filterRoomDoorMidpoints(this.doorPoints, space.worldPolygon),
      });
      this.setData({ infoTitle: description.title, infoDesc: description.desc });
      return;
    }
    const description = space.cameraDescriptions[space.presetIndex];
    this.setData({
      infoTitle: description?.title ?? "最佳视角",
      infoDesc: description?.desc ?? "预计呈现该空间整体布局",
    });
  },

  onCameraTap(e: WechatMiniprogram.CustomEvent<CameraTapDetail>): void {
    const space = this.data.active;
    if (!space) {
      return;
    }
    const { role, presetIndex } = e.detail;
    trackRenderSpaceEvent("render_space_camera_tap", {
      page_version: "plan",
      role,
      room_id: space.roomId,
    });
    if (role === "rendered") {
      this.showRenderedResult(space);
      return;
    }
    const index = typeof presetIndex === "number" ? presetIndex : -1;
    // 点当前已选标记:不重置相机(保留微调);结果可展示则回看
    if (index < 0 || index === space.presetIndex) {
      if (isResultEligible(space, selectedCameraForSpace(space, this.cameraByRoom))) {
        this.setData({ viewMode: "result" });
        this.syncStage();
      }
      return;
    }
    // 点其他标记:重置到对应原始预设
    this.cameraByRoom[space.roomId] = space.presets[index];
    this.writeStoredCameras();
    this.setData({ viewMode: "plan" });
    this.updateSpace(space.roomId, { presetIndex: index });
    this.rebuildCameraMarkers(this.data.active ?? space);
    this.syncStage();
  },

  onCameraDrag(e: WechatMiniprogram.CustomEvent<CameraDragDetail>): void {
    const space = this.data.active;
    if (!space || !this.structure) {
      return;
    }
    const scale = getSnapshotStageScale(this.structure, space.roomId);
    if (!scale) {
      return;
    }
    const { handle, phase, stageDx, stageDy } = e.detail;
    // 舞台增量 → 世界毫米(舞台 Y 向下、世界 Y 向上,取反)
    const worldDx = stageDx / scale;
    const worldDy = -stageDy / scale;

    if (phase === "start") {
      this.dragBaseCamera = selectedCameraForSpace(space, this.cameraByRoom);
      return;
    }
    const base = this.dragBaseCamera;
    if (!base) {
      return;
    }
    const next = applyCameraDelta(base, handle, worldDx, worldDy);

    if (phase === "move") {
      // 实时跟随(连续,不吸附)
      this.cameraByRoom[space.roomId] = next;
      this.rebuildCameraMarkers(this.data.active ?? space);
      return;
    }

    // end:先吸附再按完整规则校验，防止 5° 取整后穿过凹口、柱体或高家具。
    const snapped = snapCameraAngle(next);
    if (!isSpaceCameraSafe(space, snapped)) {
      this.cameraByRoom[space.roomId] = base;
      wx.showToast({ title: "视线被墙体、柱体或高家具遮挡", icon: "none" });
    } else {
      this.cameraByRoom[space.roomId] = snapped;
      this.writeStoredCameras();
    }
    this.dragBaseCamera = null;
    // 微调生效:viewMode 落 plan(指纹变化同时使 resultEligible 脱钩)
    this.setData({ viewMode: "plan" });
    this.rebuildCameraMarkers(this.data.active ?? space);
    this.syncStage();
  },

  // 查看已出图:完整状态转移(当前选择=出图机位 → 指纹恢复相等 → result)
  showRenderedResult(space: SpaceItem): void {
    if (space.renderedCamera && isSpaceCameraSafe(space, space.renderedCamera)) {
      this.cameraByRoom[space.roomId] = space.renderedCamera;
      this.writeStoredCameras();
      this.updateSpace(space.roomId, { presetIndex: space.renderedPresetIndex });
    } else if (space.renderedCamera) {
      wx.showToast({ title: "历史视角已不符合当前安全规则", icon: "none" });
      return;
    }
    this.setData({ viewMode: "result" });
    this.rebuildCameraMarkers(this.data.active ?? space);
    this.syncStage();
  },

  onAdjustCamera(): void {
    this.setData({ viewMode: "plan" });
    this.syncStage();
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
  },

  // 大图区状态机:showResult = viewMode(用户操作) × resultEligible(派生);
  // 渲染中遮罩与按钮态同 3D 版口径
  syncStage(): void {
    const active = this.data.active;
    const selected = active
      ? selectedCameraForSpace(active, this.cameraByRoom)
      : null;
    const eligible = active
      ? isResultEligible(active, selected)
      : false;
    const showResult = this.data.viewMode === "result" && eligible;
    const quotaExhausted = this.data.quota?.remaining === 0;
    const quotaBlocksNewJob = Boolean(
      active &&
      quotaExhausted &&
      active.state !== "failed" &&
      !this.isSameJobRetry(active),
    );
    this.setData({
      showResult,
      resultBadge: active ? this.resultBadgeText(active) : "",
      renderDisabled:
        !active
        || !isSpaceCameraSafe(active, selected)
        || active.state === "rendering"
        || quotaBlocksNewJob,
      renderButtonText:
        active && !isSpaceCameraSafe(active, selected)
          ? "暂无安全视角"
          : quotaBlocksNewJob
          ? "今日次数已用完"
          : active?.state === "rendering"
            ? "渲染中…"
            : active?.state === "failed"
              ? "重新渲染"
              : active?.state === "done"
                ? showResult
                  ? "重新渲染"
                  : "渲染该视角"
                : "渲染该空间",
    });
  },

  resultBadgeText(space: SpaceItem): string {
    if (space.renderedCameraKind === "default") {
      return `默认构图 · ${space.label}`;
    }
    if (space.renderedPresetIndex >= 0) {
      return `最佳视角 · ${space.label}`;
    }
    return `自定义视角 · ${space.label}`;
  },

  writeStoredCameras(): void {
    if (!this.cameraCacheScope) {
      return;
    }
    writeStoredCameras(this.cameraCacheScope, this.cameraByRoom);
  },

  // ── 渲染编排(与 3D 版同业务口径:扣费确认/重试/冲正/轮询/进度模拟) ──

  isSameJobRetry(space: SpaceItem): boolean {
    const camera = selectedCameraForSpace(space, this.cameraByRoom);
    return Boolean(
      space.state === "failed" &&
      space.jobId &&
      space.sceneId &&
      space.cameraKey === cameraKeyOf(camera),
    );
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

  async confirmAndRenderSpace(space: SpaceItem): Promise<void> {
    const quotaText = this.data.quota
      ? `今日剩余 ${this.data.quota.remaining}/${this.data.quota.daily_limit} 次。`
      : "";
    const failureText =
      space.state === "failed" ? "系统会先尝试返还上次失败任务的额度。" : "";
    const confirmed = await showRenderChargeConfirm(
      `渲染「${space.label}」的新空间或新视角将扣 1 次。${quotaText}${failureText}`,
    );
    if (confirmed) {
      trackRenderSpaceEvent("render_space_render_tap", {
        page_version: "plan",
        room_id: space.roomId,
      });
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
      // 额度刷新失败不影响已进入队列的任务;下次新建仍由后端做最终校验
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
    const selectedViewport = space.viewportContract
      ? viewportForCamera(space.viewportContract, camera)
      : null;
    const prevState = space.state;
    const prevJobId = space.jobId;
    const prevSceneId = space.sceneId;
    const prevCameraKey = space.cameraKey;
    // 出图机位身份:无预设空间=default;与某预设指纹相等=preset,否则 custom
    const matchedPresetIndex = camera
      ? space.presets.findIndex((preset) => cameraKeyOf(preset) === key)
      : -1;
    const renderedCameraKind: RenderedCameraKind =
      matchedPresetIndex >= 0
          ? "preset"
          : "custom";
    this.updateSpace(roomId, {
      state: "rendering",
      imageUrl: "",
      renderedCamera: camera,
      renderedCameraKind,
      renderedPresetIndex: matchedPresetIndex,
      cameraKey: key,
    });
    this.startProgress();
    this.syncStage();
    try {
      // 失败且机位未变:优先同 job 重试(不扣新额度);机位变了或不可重试 → 冲正后新建
      if (prevState === "failed" && prevJobId && prevSceneId && prevCameraKey === key) {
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
            this.syncStage();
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
          // 所见即所得:当前安全机位必须显式提交，禁止退回无家具约束的默认构图。
          room_cameras: [
            {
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
                }
                : {}),
            },
          ],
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
      this.syncStage();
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
        this.setData({ renderProgress: 100 });
        const url = sceneImageUrl(scene);
        if (!url) {
          this.updateSpace(roomId, { state: "failed", jobId, sceneId });
          this.syncStage();
          return;
        }
        this.updateSpace(roomId, { state: "done", imageUrl: url, jobId, sceneId });
        trackRenderSpaceEvent("render_space_render_success", {
          page_version: "plan",
          room_id: roomId,
        });
        // 完成落 result(出图机位即提交机位,指纹必然相等)
        this.setData({ viewMode: "result" });
        const active = this.data.active;
        if (active) {
          this.rebuildCameraMarkers(active);
        }
        this.syncStage();
      } else if (isRenderJobFailed(job.status)) {
        this.stopPolling();
        this.stopProgress();
        this.updateSpace(roomId, { state: "failed", jobId, sceneId });
        this.setData({ viewMode: "plan" });
        this.syncStage();
      }
    };
    void tick();
    this.pollingTimer = setInterval(() => void tick(), env.pollingIntervalMs);
  },

  stopPolling(): void {
    if (this.pollingTimer !== null) {
      clearInterval(this.pollingTimer);
      this.pollingTimer = null;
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
          if (scene.status === "SUCCEEDED") {
            this.applyRestoredDone(space, job, scene);
          } else if (scene.status === "FAILED" || isRenderJobFailed(job.status)) {
            this.updateSpace(roomId, {
              state: "failed",
              jobId: job.id,
              sceneId,
              cameraKey: cameraKeyOf(restoredCamera),
            });
          } else if (!isRenderJobResultReady(job.status)) {
            this.updateSpace(roomId, {
              state: "rendering",
              jobId: job.id,
              sceneId,
              cameraKey: cameraKeyOf(restoredCamera),
            });
            this.pollSpace(roomId, job.id);
          }
        }
      }
      // 恢复后重选当前空间:被恢复为 done 的空间按指纹重新判定 resultEligible
      if (this.data.activeRoomId) {
        this.selectSpace(this.data.activeRoomId);
      }
    } catch {
      // 恢复失败不影响普通流程
    }
  },

  applyRestoredDone(
    space: SpaceItem,
    job: RenderJobResult,
    scene: NonNullable<RenderJobResult["scenes"]>[number],
  ): void {
    const url = sceneImageUrl(scene);
    const restoredCamera = cameraFromSceneParams(scene.camera_params);
    if (!url) {
      this.updateSpace(space.roomId, {
        state: "failed",
        jobId: job.id,
        sceneId: scene.id ?? "",
        cameraKey: cameraKeyOf(restoredCamera),
      });
      return;
    }
    // 出图机位身份:camera_params 缺失=默认构图;匹配预设=preset,否则 custom
    const matchedPresetIndex = restoredCamera
      ? space.presets.findIndex(
          (preset) => cameraKeyOf(preset) === cameraKeyOf(restoredCamera),
        )
      : -1;
    const renderedCameraKind: RenderedCameraKind = !restoredCamera
      ? "default"
      : matchedPresetIndex >= 0
        ? "preset"
        : "custom";
    this.updateSpace(space.roomId, {
      imageUrl: url,
      state: "done",
      jobId: job.id,
      sceneId: scene.id ?? "",
      renderedCamera: restoredCamera,
      renderedCameraKind,
      renderedPresetIndex: matchedPresetIndex,
      cameraKey: cameraKeyOf(restoredCamera),
    });
  },

  // 大图加载失败:先尝试 downloadFile→本地临时路径(绕过部分 <image> 直链异常),
  // 再失败回退平面选版(保留 done 以便「重新渲染」)
  handleStageImageError(): void {
    const roomId = this.data.activeRoomId;
    const remoteUrl = this.data.active?.imageUrl ?? "";
    if (!roomId) {
      return;
    }
    if (remoteUrl.startsWith("http://") || remoteUrl.startsWith("https://")) {
      void this.rematerializeStageImage(roomId, remoteUrl);
      return;
    }
    this.fallbackStageToPlan(roomId);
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
    this.fallbackStageToPlan(roomId);
    wx.showToast({ title: "效果图加载失败,已回退平面", icon: "none" });
  },

  fallbackStageToPlan(roomId: string): void {
    this.updateSpace(roomId, { imageUrl: "" });
    this.setData({ viewMode: "plan" });
    this.syncStage();
  },
});
