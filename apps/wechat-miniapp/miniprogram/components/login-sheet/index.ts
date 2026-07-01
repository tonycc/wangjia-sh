import {
  bindWechatPhone,
  devLogin,
  getErrorMessage,
  wechatLogin,
} from "../../services/api";
import { saveSessionPhone } from "../../services/session";

function wxLogin(): Promise<string> {
  return new Promise((resolve, reject) => {
    wx.login({
      fail(error) {
        reject(new Error(error.errMsg || "微信登录失败"));
      },
      success(result) {
        if (!result.code) {
          reject(new Error("微信登录失败"));
          return;
        }
        resolve(result.code);
      },
    });
  });
}

Component({
  properties: {
    visible: {
      type: Boolean,
      value: false,
    },
  },

  data: {
    agreed: false,
    errorMessage: "",
    loading: false,
  },

  methods: {
    handleToggleAgreed() {
      this.setData({ agreed: !this.data.agreed });
    },

    handleClose() {
      this.setData({ errorMessage: "" });
      this.triggerEvent("close");
    },

    handleOpenAgreement() {
      wx.navigateTo({ url: "/pages/user-agreement/index" });
    },

    handleOpenPrivacy() {
      wx.navigateTo({ url: "/pages/privacy-policy/index" });
    },

    async handleGetPhoneNumber(event: WechatMiniprogram.ButtonGetPhoneNumber) {
      const { code, errMsg } = event.detail;

      if (errMsg !== "getPhoneNumber:ok" || !code) {
        this.setData({ errorMessage: "需要授权手机号后继续" });
        return;
      }

      this.setData({ errorMessage: "", loading: true });

      try {
        const isDev = wx.getAccountInfoSync().miniProgram.envVersion === "develop";

        if (isDev) {
          await devLogin("dev-test-user", "13800138000");
        } else {
          const wxCode = await wxLogin();
          await wechatLogin(wxCode);
          const user = await bindWechatPhone(code);
          saveSessionPhone(user.phone ?? null);
        }

        this.setData({ loading: false });
        this.triggerEvent("success");
      } catch (error) {
        this.setData({
          errorMessage: getErrorMessage(error, "登录失败，请重试"),
          loading: false,
        });
      }
    },
  },
});
