import type { FloorPlanSearchResult } from "../../services/api";
import {
  createFloorplanSnapshot,
  getErrorMessage,
  getSelectedPlan,
  saveSelectedRoomNameOverrides,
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

type ViewMode = "2d" | "3d";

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

Page({
  data: {
    canvasScale: 1,
    errorMessage: "",
    loading: false,
    openingSegments: [] as PlanOpening[],
    plan: null as FloorPlanSearchResult | null,
    roomNameOptions: ROOM_NAME_OPTIONS,
    rooms: [] as ConfirmRoom[],
    selectedRoomAreaText: "",
    selectedRoomId: "",
    selectedRoomName: "",
    showRoomNamePanel: false,
    structureElements: [] as PlanElement[],
    threeSceneData: null as ThreeSceneData | null,
    viewMode: "2d" as ViewMode,
    wallSegments: [] as PlanLine[],
  },

  onLoad() {
    const plan = getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    this.setData({
      canvasScale: 1,
      errorMessage: "",
      loading: true,
      openingSegments: [],
      plan,
      rooms: [],
      selectedRoomAreaText: "",
      selectedRoomId: "",
      selectedRoomName: "",
      showRoomNamePanel: false,
      structureElements: [],
      threeSceneData: null,
      wallSegments: [],
    });

    void this.loadStructure(plan);
  },

  onShow() {
    if (!this.data.plan || this.data.loading) {
      return;
    }

    void this.loadStructure(this.data.plan);
  },

  async onPullDownRefresh() {
    const plan = this.data.plan ?? getSelectedPlan();

    if (!plan) {
      this.setData({ errorMessage: "请先选择户型" });
      wx.stopPullDownRefresh();
      return;
    }

    if (!this.data.plan) {
      this.setData({ plan });
    }

    try {
      await this.loadStructure(plan);
    } finally {
      wx.stopPullDownRefresh();
    }
  },

  async loadStructure(plan: FloorPlanSearchResult) {
    this.setData({
      errorMessage: "",
      loading: true,
      openingSegments: [],
      rooms: [],
      selectedRoomAreaText: "",
      selectedRoomId: "",
      selectedRoomName: "",
      showRoomNamePanel: false,
      structureElements: [],
      threeSceneData: null,
      wallSegments: [],
    });

    try {
      const snapshots = await createFloorplanSnapshot(plan.plan_id, {
        city: plan.city,
        community_name: plan.community_name,
        name: plan.name,
        area_square_meters: plan.area_square_meters,
        room_summary: plan.room_summary,
        thumbnail_url: plan.thumbnail_url,
        community_id: plan.community_id,
        province: plan.province,
      });
      const confirmStructure = toConfirmStructure(snapshots.structure_snapshot);
      const threeSceneData = toThreeSceneData(snapshots.structure_snapshot);

      if (confirmStructure.rooms.length === 0) {
        this.setData({
          errorMessage: "后端未返回可确认的空间数据",
          loading: false,
          openingSegments: [],
          rooms: [],
          structureElements: [],
          threeSceneData: null,
          wallSegments: [],
        });
        return;
      }

      this.setData({
        errorMessage: "",
        loading: false,
        openingSegments: confirmStructure.openingSegments,
        rooms: confirmStructure.rooms,
        structureElements: confirmStructure.structureElements,
        threeSceneData,
        wallSegments: confirmStructure.wallSegments,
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

  handleSwitchMode(event: WechatMiniprogram.TouchEvent) {
    const viewMode = String(event.currentTarget.dataset.mode ?? "");

    if (viewMode !== "2d" && viewMode !== "3d") {
      return;
    }

    this.setData({ viewMode });
  },

  handleViewerScaleChange(event: { detail: { scale: number } }) {
    this.setData({ canvasScale: event.detail.scale });
  },

  handleRoomTap(event: { detail: { roomId: string } }) {
    const selectedRoomId = event.detail.roomId;
    const selectedRoom = findRoom(this.data.rooms, selectedRoomId);

    if (!selectedRoom) {
      return;
    }

    this.setData({
      selectedRoomAreaText: selectedRoom.areaText,
      selectedRoomId,
      selectedRoomName: selectedRoom.name,
      showRoomNamePanel: true,
    });
  },

  handleSelectRoomName(event: WechatMiniprogram.TouchEvent) {
    const name = String(event.currentTarget.dataset.name ?? "");
    const selectedRoomId = this.data.selectedRoomId;

    if (!name || !selectedRoomId) {
      return;
    }

    const rooms = this.data.rooms.map((room) =>
      room.id === selectedRoomId ? { ...room, name } : room,
    );

    this.setData({
      rooms,
      selectedRoomName: name,
    });
  },

  handleCloseRoomNamePanel() {
    this.setData({ showRoomNamePanel: false });
  },

  handleBack() {
    if (getCurrentPages().length > 1) {
      wx.navigateBack();
      return;
    }

    wx.reLaunch({ url: "/pages/plan-search/index" });
  },

  handleConfirm() {
    if (!this.data.plan || this.data.rooms.length === 0) {
      this.setData({ errorMessage: "请先选择户型" });
      return;
    }

    saveSelectedRoomNameOverrides(
      this.data.rooms.map((room) => ({
        name: room.name,
        room_id: room.id,
      })),
    );
    wx.navigateTo({ url: "/pages/style-select/index" });
  },
});
