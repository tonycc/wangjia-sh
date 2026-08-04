import type {
  FloorPlanSearchResult,
  StructureSnapshot,
  WallEditCapability,
  WallEditOperation,
} from "../../services/api";
import {
  applyWallEdits,
  createFloorplanSnapshot,
  createIdempotencyKey,
  getErrorMessage,
  getSelectedPlan,
  getWallEditCapabilities,
  getWallEditErrorCode,
  saveSelectedRoomNameOverrides,
  saveSelectedStructureSnapshot,
} from "../../services/api";
import type {
  ConfirmRoom,
  PlanElement,
  PlanLine,
  PlanOpening,
} from "../../lib/floorplan/plan-view";
import { findRoom, toConfirmStructure } from "../../lib/floorplan/plan-view";
import type { ThreeSceneData } from "../../lib/floorplan/three-scene";
import { toThreeSceneData } from "../../lib/floorplan/three-scene";
import { getRecordList, getString } from "../../lib/floorplan/parse";
import {
  applyWallEditOperationsLocally,
  countHostedOpenings,
  projectWallMove,
} from "../../lib/floorplan/wall-editing";

type ViewMode = "2d" | "3d";

type MoveSession = {
  invalid: boolean;
  operation: Extract<WallEditOperation, { type: "MOVE_WALL" }> | null;
  totalX: number;
  totalY: number;
  wallId: string;
};

type FloorplanEditState = {
  capabilities: WallEditCapability[];
  draftSnapshot: StructureSnapshot | null;
  moveSession: MoveSession | null;
  operations: WallEditOperation[];
  redoOperations: WallEditOperation[];
  roomNameHistory: Map<string, string>;
  roomNameOverrides: Map<string, string>;
  sourceSnapshot: StructureSnapshot | null;
  submitIdempotencyKey: string | null;
};

const ROOM_NAME_OPTIONS = [
  "客餐厅",
  "主卧",
  "次卧",
  "儿童房",
  "厨房",
  "卫生间",
  "阳台",
  "书房",
  "玄关",
  "衣帽间",
  "储物间",
  "其他",
];
const MAX_WALL_EDIT_OPERATIONS = 20;

const BLOCKED_REASON_MESSAGES: Record<string, string> = {
  CURVED_OR_UNSUPPORTED_WALL: "弧形或斜向墙体暂不支持编辑",
  EXTERIOR_WALL: "外墙不可编辑",
  INVALID_ADJACENCY: "该墙体不是两个空间的有效共享边界",
  INVALID_ENDPOINT_SUPPORT: "墙体端点缺少可靠支撑，暂不可编辑",
  LOAD_BEARING_WALL: "承重墙不可编辑",
  STRUCTURAL_ELEMENT_CONFLICT: "墙体与柱、梁等结构构件相连，不可编辑",
  UNKNOWN_LOAD_BEARING: "无法确认是否承重，出于安全原因不可编辑",
  WALL_GEOMETRY_INVALID: "墙体几何数据异常，暂不可编辑",
  WALL_TOO_SHORT: "墙体长度过短，暂不可编辑",
};

const SUBMIT_ERROR_MESSAGES: Record<string, string> = {
  COORDINATE_OUT_OF_RANGE: "调整范围超出户型边界，请撤销后重试",
  HOSTED_OPENING_CONFIRMATION_REQUIRED: "请确认同步移除墙上的门窗",
  IDEMPOTENCY_PAYLOAD_CONFLICT: "编辑内容已变化，请重新提交",
  MOVE_VECTOR_INVALID: "墙体移动距离无效，请重新拖动",
  MOVE_VECTOR_NOT_NORMAL: "墙体只能沿垂直方向平移",
  OPENING_OUTSIDE_HOST_WALL: "移动后门窗超出墙体范围，请调整距离",
  ROOM_AREA_TOO_SMALL: "调整后存在面积小于 0.5㎡ 的空间",
  ROOM_BOUNDARY_NOT_CLOSED: "调整后空间边界未闭合",
  ROOM_MERGE_TOPOLOGY_INVALID: "两个空间无法安全合并",
  ROOM_OVERLAP: "调整后空间发生重叠",
  ROOM_SELF_INTERSECTION: "调整后空间边界发生交叉",
  STRUCTURAL_ELEMENT_CONFLICT: "墙体调整与柱、梁等结构构件冲突",
  TOO_MANY_OPERATIONS: "墙体调整已达到 20 次，请撤销部分操作后继续",
  WALL_NOT_EDITABLE: "该墙体当前不可编辑，请恢复后重试",
  WALL_OVERLAP: "调整后墙体发生重叠",
};

const editStateMap = new WeakMap<object, FloorplanEditState>();

function createEditState(): FloorplanEditState {
  return {
    capabilities: [],
    draftSnapshot: null,
    moveSession: null,
    operations: [],
    redoOperations: [],
    roomNameHistory: new Map(),
    roomNameOverrides: new Map(),
    sourceSnapshot: null,
    submitIdempotencyKey: null,
  };
}

function getEditState(page: object): FloorplanEditState {
  let state = editStateMap.get(page);
  if (!state) {
    state = createEditState();
    editStateMap.set(page, state);
  }
  return state;
}

function cloneSnapshot(snapshot: StructureSnapshot): StructureSnapshot {
  return JSON.parse(JSON.stringify(snapshot)) as StructureSnapshot;
}

function snapshotRoomId(room: Record<string, unknown>): string {
  return getString(room.roomId) || getString(room.id);
}

function applyRoomNames(
  snapshot: StructureSnapshot,
  overrides: ReadonlyMap<string, string>,
): void {
  for (const room of getRecordList(snapshot.rooms)) {
    const name = overrides.get(snapshotRoomId(room));
    if (name) {
      room.name = name;
    }
  }
}

function syncActiveRoomNames(
  snapshot: StructureSnapshot,
  state: FloorplanEditState,
): void {
  const validRoomIds = new Set(getRecordList(snapshot.rooms).map(snapshotRoomId));
  for (const roomId of state.roomNameOverrides.keys()) {
    if (!validRoomIds.has(roomId)) {
      state.roomNameOverrides.delete(roomId);
    }
  }
  for (const roomId of validRoomIds) {
    const historicalName = state.roomNameHistory.get(roomId);
    if (historicalName) {
      state.roomNameOverrides.set(roomId, historicalName);
    }
  }
}

function confirmModal(title: string, content: string, confirmText = "确认"): Promise<boolean> {
  return new Promise((resolve) => {
    wx.showModal({
      cancelText: "取消",
      confirmText,
      content,
      success: (result) => resolve(result.confirm),
      title,
    });
  });
}

function operationId(scope: string): string {
  return createIdempotencyKey(scope).slice(0, 128);
}

Page({
  data: {
    canDeleteSelectedWall: false,
    canMoveSelectedWall: false,
    canRedo: false,
    canUndo: false,
    canvasScale: 1,
    editCount: 0,
    editErrorMessage: "",
    errorMessage: "",
    hasEdits: false,
    loading: false,
    openingSegments: [] as PlanOpening[],
    plan: null as FloorPlanSearchResult | null,
    roomNameOptions: ROOM_NAME_OPTIONS,
    rooms: [] as ConfirmRoom[],
    selectedRoomAreaText: "",
    selectedRoomId: "",
    selectedRoomName: "",
    selectedWallId: "",
    showRoomNamePanel: false,
    structureElements: [] as PlanElement[],
    structureSnapshotId: "",
    submitting: false,
    threeSceneData: null as ThreeSceneData | null,
    viewMode: "2d" as ViewMode,
    wallMoveActive: false,
    wallMoveInvalid: false,
    wallSegments: [] as PlanLine[],
  },

  onLoad() {
    editStateMap.set(this, createEditState());
    const plan = getSelectedPlan();
    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    this.setData({ plan });
    void this.loadStructure(plan);
  },

  onShow() {
    if (!this.data.plan || this.data.loading || getEditState(this).sourceSnapshot) {
      return;
    }
    void this.loadStructure(this.data.plan);
  },

  onUnload() {
    editStateMap.delete(this);
  },

  async onPullDownRefresh() {
    const plan = this.data.plan ?? getSelectedPlan();
    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      wx.stopPullDownRefresh();
      return;
    }

    const state = getEditState(this);
    if (
      state.operations.length > 0
      && !(await confirmModal("放弃当前调整？", "刷新将恢复为原始户型，未提交的墙体调整不会保留。", "放弃调整"))
    ) {
      wx.stopPullDownRefresh();
      return;
    }

    try {
      editStateMap.set(this, createEditState());
      await this.loadStructure(plan);
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadStructure(plan: FloorPlanSearchResult) {
    this.setData({
      canDeleteSelectedWall: false,
      canMoveSelectedWall: false,
      canRedo: false,
      canUndo: false,
      canvasScale: 1,
      editCount: 0,
      editErrorMessage: "",
      errorMessage: "",
      hasEdits: false,
      loading: true,
      openingSegments: [],
      rooms: [],
      selectedRoomId: "",
      selectedWallId: "",
      showRoomNamePanel: false,
      structureElements: [],
      structureSnapshotId: "",
      threeSceneData: null,
      wallMoveActive: false,
      wallMoveInvalid: false,
      wallSegments: [],
    });

    try {
      const snapshots = await createFloorplanSnapshot(plan.plan_id, {
        area_square_meters: plan.area_square_meters,
        city: plan.city,
        community_id: plan.community_id,
        community_name: plan.community_name,
        name: plan.name,
        province: plan.province,
        room_summary: plan.room_summary,
        thumbnail_url: plan.thumbnail_url,
      });
      const capabilityResponse = await getWallEditCapabilities(snapshots.structure_snapshot.id);
      const state = getEditState(this);
      state.capabilities = capabilityResponse.walls ?? [];
      state.sourceSnapshot = cloneSnapshot(snapshots.structure_snapshot);
      state.draftSnapshot = cloneSnapshot(snapshots.structure_snapshot);
      state.operations = [];
      state.redoOperations = [];
      state.submitIdempotencyKey = null;

      if (!this.renderDraft(state.draftSnapshot)) {
        return;
      }
      this.setData({
        loading: false,
        structureSnapshotId: snapshots.structure_snapshot.id,
      });
    } catch (error) {
      this.setData({
        errorMessage: getErrorMessage(error, "户型结构加载失败"),
        loading: false,
        openingSegments: [],
        rooms: [],
        structureElements: [],
        threeSceneData: null,
        wallSegments: [],
      });
    }
  },

  renderDraft(snapshot: StructureSnapshot): boolean {
    const state = getEditState(this);
    syncActiveRoomNames(snapshot, state);
    applyRoomNames(snapshot, state.roomNameOverrides);
    state.draftSnapshot = snapshot;
    const confirmStructure = toConfirmStructure(snapshot);
    if (confirmStructure.rooms.length === 0) {
      this.setData({ errorMessage: "后端未返回可确认的空间数据", loading: false });
      return false;
    }

    const selectedRoom = findRoom(confirmStructure.rooms, this.data.selectedRoomId);
    this.setData({
      canRedo: state.redoOperations.length > 0,
      canUndo: state.operations.length > 0,
      editCount: state.operations.length,
      hasEdits: state.operations.length > 0,
      openingSegments: confirmStructure.openingSegments,
      rooms: confirmStructure.rooms,
      selectedRoomAreaText: selectedRoom?.areaText ?? "",
      selectedRoomId: selectedRoom?.id ?? "",
      selectedRoomName: selectedRoom?.name ?? "",
      showRoomNamePanel: selectedRoom ? this.data.showRoomNamePanel : false,
      structureElements: confirmStructure.structureElements,
      threeSceneData: toThreeSceneData(snapshot),
      wallSegments: confirmStructure.wallSegments,
    });
    return true;
  },

  rebuildCommittedDraft(): boolean {
    const state = getEditState(this);
    if (!state.sourceSnapshot) {
      return false;
    }
    try {
      const result = applyWallEditOperationsLocally(state.sourceSnapshot, state.operations);
      this.setData({ editErrorMessage: "", wallMoveInvalid: false });
      return this.renderDraft(result.snapshot);
    } catch (error) {
      this.setData({
        editErrorMessage: getErrorMessage(error, "无法恢复当前编辑草稿"),
        wallMoveInvalid: true,
      });
      return false;
    }
  },

  handleSwitchMode(event: WechatMiniprogram.TouchEvent) {
    const viewMode = String(event.currentTarget.dataset.mode ?? "");
    if (viewMode !== "2d" && viewMode !== "3d") {
      return;
    }
    this.setData({
      selectedWallId: viewMode === "3d" ? "" : this.data.selectedWallId,
      viewMode,
      wallMoveActive: false,
      wallMoveInvalid: false,
    });
  },

  handleViewerScaleChange(event: { detail: { scale: number } }) {
    this.setData({ canvasScale: event.detail.scale });
  },

  handleRoomTap(event: { detail: { roomId: string } }) {
    const selectedRoom = findRoom(this.data.rooms, event.detail.roomId);
    if (!selectedRoom) {
      return;
    }
    this.setData({
      canDeleteSelectedWall: false,
      canMoveSelectedWall: false,
      selectedRoomAreaText: selectedRoom.areaText,
      selectedRoomId: selectedRoom.id,
      selectedRoomName: selectedRoom.name,
      selectedWallId: "",
      showRoomNamePanel: true,
      wallMoveActive: false,
      wallMoveInvalid: false,
    });
  },

  handleSelectRoomName(event: WechatMiniprogram.TouchEvent) {
    const name = String(event.currentTarget.dataset.name ?? "");
    const selectedRoomId = this.data.selectedRoomId;
    if (!name || !selectedRoomId) {
      return;
    }
    const state = getEditState(this);
    state.roomNameHistory.set(selectedRoomId, name);
    state.roomNameOverrides.set(selectedRoomId, name);
    if (state.draftSnapshot) {
      applyRoomNames(state.draftSnapshot, state.roomNameOverrides);
    }
    this.setData({
      rooms: this.data.rooms.map((room) => room.id === selectedRoomId ? { ...room, name } : room),
      selectedRoomName: name,
      threeSceneData: state.draftSnapshot ? toThreeSceneData(state.draftSnapshot) : null,
    });
  },

  handleCloseRoomNamePanel() {
    this.setData({ showRoomNamePanel: false });
  },

  handleWallTap(event: { detail: { wallId: string } }) {
    const state = getEditState(this);
    const capability = state.capabilities.find((item) => item.wall_id === event.detail.wallId);
    if (!capability?.editable) {
      wx.showToast({
        icon: "none",
        title: BLOCKED_REASON_MESSAGES[capability?.blocked_reason ?? ""] ?? "该墙体暂不可编辑",
      });
      this.handleCancelWallSelection();
      return;
    }

    this.setData({
      canDeleteSelectedWall: capability.allowed_operations.includes("DELETE_WALL"),
      canMoveSelectedWall: capability.allowed_operations.includes("MOVE_WALL"),
      selectedRoomId: "",
      selectedWallId: capability.wall_id,
      showRoomNamePanel: false,
      wallMoveActive: false,
      wallMoveInvalid: false,
    });
  },

  handleCancelWallSelection() {
    getEditState(this).moveSession = null;
    this.setData({
      canDeleteSelectedWall: false,
      canMoveSelectedWall: false,
      selectedWallId: "",
      wallMoveActive: false,
      wallMoveInvalid: false,
    });
    this.rebuildCommittedDraft();
  },

  handleStartWallMove() {
    if (!this.data.canMoveSelectedWall || !this.data.selectedWallId) {
      return;
    }
    const activating = !this.data.wallMoveActive;
    getEditState(this).moveSession = null;
    this.setData({
      editErrorMessage: "",
      wallMoveActive: activating,
      wallMoveInvalid: false,
    });
    if (activating) {
      wx.showToast({ icon: "none", title: "请垂直拖动选中的墙体" });
    } else {
      this.rebuildCommittedDraft();
    }
  },

  handleWallMove(event: {
    detail: { phase: "start" | "move" | "end"; wallId: string; worldDx: number; worldDy: number };
  }) {
    const state = getEditState(this);
    if (!this.data.wallMoveActive || event.detail.wallId !== this.data.selectedWallId) {
      return;
    }

    if (event.detail.phase === "start") {
      state.moveSession = {
        invalid: false,
        operation: null,
        totalX: 0,
        totalY: 0,
        wallId: event.detail.wallId,
      };
      return;
    }

    const session = state.moveSession;
    if (!session || !state.sourceSnapshot) {
      return;
    }
    if (event.detail.phase === "move") {
      session.totalX += event.detail.worldDx;
      session.totalY += event.detail.worldDy;
      try {
        const committed = applyWallEditOperationsLocally(
          state.sourceSnapshot,
          state.operations,
        ).snapshot;
        const projected = projectWallMove(
          committed,
          session.wallId,
          session.totalX,
          session.totalY,
        );
        if (Math.hypot(projected.deltaX, projected.deltaY) < 1) {
          session.operation = null;
          session.invalid = false;
          this.setData({ wallMoveInvalid: false });
          this.renderDraft(committed);
          return;
        }
        const operation: Extract<WallEditOperation, { type: "MOVE_WALL" }> = {
          delta_x_mm: projected.deltaX,
          delta_y_mm: projected.deltaY,
          operation_id: operationId("wall-move"),
          type: "MOVE_WALL",
          wall_id: session.wallId,
        };
        const preview = applyWallEditOperationsLocally(
          state.sourceSnapshot,
          [...state.operations, operation],
        );
        session.operation = operation;
        session.invalid = false;
        this.setData({ editErrorMessage: "", wallMoveInvalid: false });
        this.renderDraft(preview.snapshot);
      } catch (error) {
        session.invalid = true;
        session.operation = null;
        this.setData({
          editErrorMessage: getErrorMessage(error, "该位置无法保持有效户型"),
          wallMoveInvalid: true,
        });
      }
      return;
    }

    let operationLimitReached = false;
    if (!session.invalid && session.operation) {
      if (state.operations.length >= MAX_WALL_EDIT_OPERATIONS) {
        operationLimitReached = true;
      } else {
        state.operations.push(session.operation);
        state.redoOperations = [];
        state.submitIdempotencyKey = null;
      }
    }
    state.moveSession = null;
    this.setData({ wallMoveActive: false });
    this.rebuildCommittedDraft();
    if (operationLimitReached) {
      this.setData({ editErrorMessage: SUBMIT_ERROR_MESSAGES.TOO_MANY_OPERATIONS });
    }
  },

  async handleDeleteWall() {
    const state = getEditState(this);
    const wallId = this.data.selectedWallId;
    if (!wallId || !this.data.canDeleteSelectedWall || !state.draftSnapshot) {
      return;
    }
    if (state.operations.length >= MAX_WALL_EDIT_OPERATIONS) {
      this.setData({ editErrorMessage: SUBMIT_ERROR_MESSAGES.TOO_MANY_OPERATIONS });
      return;
    }
    const hostedOpeningCount = countHostedOpenings(state.draftSnapshot, wallId);
    const openingNotice = hostedOpeningCount > 0
      ? `，并同步移除墙上的 ${hostedOpeningCount} 个门窗`
      : "";
    if (!(await confirmModal("确认删除墙体？", `相邻两个空间将合并${openingNotice}。`, "删除并合并"))) {
      return;
    }

    const previousRoomIds = new Set(this.data.rooms.map((room) => room.id));
    const operation: Extract<WallEditOperation, { type: "DELETE_WALL" }> = {
      operation_id: operationId("wall-delete"),
      remove_hosted_openings: hostedOpeningCount > 0,
      type: "DELETE_WALL",
      wall_id: wallId,
    };
    state.operations.push(operation);
    state.redoOperations = [];
    state.submitIdempotencyKey = null;
    if (!this.rebuildCommittedDraft()) {
      state.operations.pop();
      this.rebuildCommittedDraft();
      return;
    }

    const mergedRoom = this.data.rooms.find((room) => !previousRoomIds.has(room.id));
    this.setData({
      canDeleteSelectedWall: false,
      canMoveSelectedWall: false,
      selectedRoomAreaText: mergedRoom?.areaText ?? "",
      selectedRoomId: mergedRoom?.id ?? "",
      selectedRoomName: mergedRoom?.name ?? "",
      selectedWallId: "",
      showRoomNamePanel: Boolean(mergedRoom),
      wallMoveActive: false,
    });
  },

  handleUndo() {
    const state = getEditState(this);
    const operation = state.operations.pop();
    if (!operation) {
      return;
    }
    state.redoOperations.push(operation);
    state.submitIdempotencyKey = null;
    this.handleCancelWallSelection();
  },

  handleRedo() {
    const state = getEditState(this);
    const operation = state.redoOperations.pop();
    if (!operation) {
      return;
    }
    state.operations.push(operation);
    state.submitIdempotencyKey = null;
    this.handleCancelWallSelection();
  },

  async handleRestoreOriginal() {
    const state = getEditState(this);
    if (state.operations.length === 0) {
      return;
    }
    if (!(await confirmModal("恢复原户型？", "所有未提交的墙体移动和删除操作都将清除。", "恢复"))) {
      return;
    }
    state.operations = [];
    state.redoOperations = [];
    for (const roomId of state.roomNameOverrides.keys()) {
      if (roomId.startsWith("merged-local-")) {
        state.roomNameOverrides.delete(roomId);
      }
    }
    for (const roomId of state.roomNameHistory.keys()) {
      if (roomId.startsWith("merged-local-")) {
        state.roomNameHistory.delete(roomId);
      }
    }
    state.submitIdempotencyKey = null;
    this.handleCancelWallSelection();
  },

  async handleBack() {
    if (
      getEditState(this).operations.length > 0
      && !(await confirmModal("放弃当前调整？", "未提交的墙体调整不会保留。", "放弃调整"))
    ) {
      return;
    }
    if (getCurrentPages().length > 1) {
      wx.navigateBack();
      return;
    }
    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  async handleConfirm() {
    const state = getEditState(this);
    if (!this.data.plan || this.data.rooms.length === 0 || !state.sourceSnapshot) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    if (state.operations.length === 0) {
      saveSelectedStructureSnapshot(this.data.plan.plan_id, state.sourceSnapshot);
      saveSelectedRoomNameOverrides(this.data.rooms.map((room) => ({
        name: room.name,
        room_id: room.id,
      })));
      wx.navigateTo({ url: "/pages/style-select/index" });
      return;
    }

    this.setData({ editErrorMessage: "", submitting: true });
    state.submitIdempotencyKey ??= createIdempotencyKey("wall-edits");
    try {
      const localRooms = this.data.rooms;
      const response = await applyWallEdits(
        state.sourceSnapshot.id,
        { operations: state.operations },
        state.submitIdempotencyKey,
      );
      const submittedRooms = toConfirmStructure(response.structure_snapshot).rooms;
      const localById = new Map(localRooms.map((room) => [room.id, room.name]));
      const localMergedNames = localRooms
        .filter((room) => room.id.startsWith("merged-local-"))
        .map((room) => room.name);
      saveSelectedRoomNameOverrides(submittedRooms.map((room) => ({
        name: localById.get(room.id)
          ?? ((response.changed_room_ids ?? []).includes(room.id) ? localMergedNames.shift() : undefined)
          ?? room.name,
        room_id: room.id,
      })));
      saveSelectedStructureSnapshot(this.data.plan.plan_id, response.structure_snapshot);
      state.sourceSnapshot = cloneSnapshot(response.structure_snapshot);
      state.draftSnapshot = cloneSnapshot(response.structure_snapshot);
      state.operations = [];
      state.redoOperations = [];
      wx.navigateTo({ url: "/pages/style-select/index" });
    } catch (error) {
      const errorCode = getWallEditErrorCode(error);
      this.setData({
        editErrorMessage: SUBMIT_ERROR_MESSAGES[errorCode ?? ""]
          ?? getErrorMessage(error, "墙体调整提交失败，请稍后重试"),
      });
    } finally {
      this.setData({ submitting: false });
    }
  },
});
