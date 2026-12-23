import { api } from "./client";

const SCRIPT_URL = "https://turing.captcha.qcloud.com/TJCaptcha.js";

interface CaptchaResult {
  /** 0 为通过，2 为用户关闭。 */
  ret: number;
  ticket: string;
  randstr: string;
}
type CaptchaConstructor = new (appId: string, done: (result: CaptchaResult) => void, options?: object) => { show(): void };

let loading: Promise<CaptchaConstructor> | null = null;

function loadScript(): Promise<CaptchaConstructor> {
  loading ??= new Promise<CaptchaConstructor>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT_URL;
    script.onload = () => {
      const { TencentCaptcha } = window as unknown as { TencentCaptcha?: CaptchaConstructor };
      if (TencentCaptcha) resolve(TencentCaptcha);
      else reject(new Error("人机验证加载失败，请重试"));
    };
    script.onerror = () => {
      script.remove();
      reject(new Error("人机验证加载失败，请重试"));
    };
    document.head.append(script);
  }).catch((error: unknown) => {
    loading = null;
    throw error;
  });
  return loading;
}

/** 弹出人机验证；用户关闭时返回 null。本地环境后端不校验，直接通过。 */
export async function passCaptcha(): Promise<{ ticket: string; randstr: string } | null> {
  const { app_id: appId } = await api.captchaConfig();
  if (appId === null || appId === undefined) return { ticket: "local", randstr: "local" };
  const Captcha = await loadScript();
  return new Promise((resolve) => {
    new Captcha(String(appId), ({ ret, ticket, randstr }) => resolve(ret === 0 ? { ticket, randstr } : null), {}).show();
  });
}
