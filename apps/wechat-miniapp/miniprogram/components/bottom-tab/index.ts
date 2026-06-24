type TabKey = "home" | "designs" | "profile";

const TAB_URLS: Record<TabKey, string> = {
  home: "/pages/home/index",
  designs: "/pages/task-list/index",
  profile: "/pages/profile/index",
};

Component({
  properties: {
    active: {
      type: String,
      value: "home",
    },
  },

  methods: {
    handleTap(event: WechatMiniprogram.TouchEvent) {
      const key = String(event.currentTarget.dataset.key ?? "home") as TabKey;

      if (key === this.properties.active) {
        return;
      }

      wx.reLaunch({ url: TAB_URLS[key] });
    },
  },
});
