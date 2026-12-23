import { shallowRef } from "vue";

interface ToastAction {
  label: string;
  run: () => void;
}
export const toast = shallowRef<{ text: string; tone: "info" | "error"; action?: ToastAction } | null>(null);
let toastTimer = 0;

export function showToast(text: string, tone: "info" | "error" = "info", action?: ToastAction) {
  toast.value = { text, tone, action };
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => { toast.value = null; }, action ? 6000 : 3200);
}

export interface Choice<T extends string = string> {
  value: T;
  label: string;
  tone?: "primary" | "danger";
}
export const dialog = shallowRef<{ title: string; text?: string; choices: Choice[]; resolve: (value: string | null) => void } | null>(null);

/** 用户取消时返回 null。 */
export function ask<T extends string>(title: string, text: string | undefined, choices: Choice<T>[]): Promise<T | null> {
  dialog.value?.resolve(null);
  return new Promise((resolve) => {
    dialog.value = {
      title,
      text,
      choices,
      resolve: (value) => {
        dialog.value = null;
        resolve(value as T | null);
      },
    };
  });
}

export function timeText(iso: string) {
  const date = new Date(iso);
  const clock = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso).setHours(0, 0, 0, 0)) / 86_400_000);
  if (days === 0) return `今天 ${clock}`;
  if (days === 1) return `昨天 ${clock}`;
  const day = `${date.getMonth() + 1}月${date.getDate()}日`;
  return date.getFullYear() === new Date().getFullYear() ? day : `${date.getFullYear()}年${day}`;
}
