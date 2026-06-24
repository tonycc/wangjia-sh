import { findShowcaseCase, type ShowcaseRoom } from "../../data/showcase-cases";
import { guardProtectedPage } from "../../services/session";

interface RoomView extends ShowcaseRoom {
  id: string;
}

Page({
  data: {
    activeRoom: null as RoomView | null,
    counterText: "",
    currentIndex: 0,
    errorMessage: "",
    floorplanImage: "",
    heroImage: "",
    heroMode: "placeholder" as "image" | "placeholder",
    isFavorited: false,
    likes: 0,
    placeholderSub: "案例图片准备中",
    placeholderTitle: "案例详情",
    rooms: [] as RoomView[],
    showFloorplan: false,
    statusBarHeight: 44,
    subtitle: "",
    title: "案例详情",
  },

  onLoad(options: Record<string, string | undefined>) {
    if (!guardProtectedPage({ requirePhoneBound: true })) {
      return;
    }

    const { statusBarHeight } = wx.getWindowInfo();
    this.setData({ statusBarHeight });

    const id = options.id ? decodeURIComponent(options.id) : "";
    const showcase = id ? findShowcaseCase(id) : undefined;

    if (!showcase) {
      this.setData({ errorMessage: "暂时无法找到该案例" });
      return;
    }

    const rooms: RoomView[] = showcase.rooms.map((room, index) => ({
      ...room,
      id: `${showcase.id}-${index}`,
    }));

    this.setData({
      floorplanImage: showcase.floorplanImage,
      likes: showcase.likes,
      rooms,
      subtitle: `${showcase.title} · ${showcase.area}`,
      title: showcase.title,
    });

    this.applyIndex(0);
  },

  onShareAppMessage() {
    return {
      imageUrl: this.data.heroImage || this.data.activeRoom?.image || "/assets/images/interior-modern.jpg",
      path: "/pages/home/index",
      title: `${this.data.title} · 装修案例`,
    };
  },

  handleBack() {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack();
    } else {
      wx.reLaunch({ url: "/pages/home/index" });
    }
  },

  handlePrev() {
    const total = this.data.rooms.length;
    if (total < 2) {
      return;
    }
    this.applyIndex((this.data.currentIndex - 1 + total) % total);
  },

  handleNext() {
    const total = this.data.rooms.length;
    if (total < 2) {
      return;
    }
    this.applyIndex((this.data.currentIndex + 1) % total);
  },

  handleSelectIndex(event: WechatMiniprogram.TouchEvent) {
    const index = Number(event.currentTarget.dataset.index ?? -1);
    if (Number.isNaN(index) || index < 0 || index >= this.data.rooms.length) {
      return;
    }
    this.applyIndex(index);
  },

  handleToggleFloorplan() {
    const showFloorplan = !this.data.showFloorplan;
    this.setData({ showFloorplan });
    this.refreshHero(this.data.currentIndex, showFloorplan);
  },

  handleToggleFavorite() {
    const isFavorited = !this.data.isFavorited;
    this.setData({ isFavorited });
    wx.showToast({
      title: isFavorited ? "已收藏" : "已取消收藏",
      icon: "none",
    });
  },

  applyIndex(index: number) {
    const total = this.data.rooms.length;
    const counterText = total > 0 ? `${index + 1} / ${total}` : "";

    this.setData({ currentIndex: index, counterText });
    this.refreshHero(index, this.data.showFloorplan);
  },

  refreshHero(index: number, showFloorplan: boolean) {
    const activeRoom = this.data.rooms[index] ?? null;

    if (showFloorplan) {
      const floorplanImage = this.data.floorplanImage;
      this.setData({
        activeRoom,
        heroImage: floorplanImage,
        heroMode: floorplanImage ? "image" : "placeholder",
        placeholderTitle: "原始户型图",
        placeholderSub: "户型结构图",
      });
      return;
    }

    if (activeRoom && activeRoom.image) {
      this.setData({
        activeRoom,
        heroImage: activeRoom.image,
        heroMode: "image",
      });
      return;
    }

    this.setData({
      activeRoom,
      heroImage: "",
      heroMode: "placeholder",
      placeholderTitle: activeRoom ? `${activeRoom.roomName}效果图` : "案例详情",
      placeholderSub: "案例图片准备中",
    });
  },
});
