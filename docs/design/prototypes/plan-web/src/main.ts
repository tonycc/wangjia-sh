import { createApp } from "vue";
import { ensureStore } from "./server";
import "./style.css";

ensureStore();
// 页面状态在首次读取登录信息时初始化，需等样例数据就绪。
void import("./App.vue").then(({ default: App }) => createApp(App).mount("#app"));
