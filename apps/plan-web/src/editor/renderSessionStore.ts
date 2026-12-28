import { ref } from "vue";
import type { RenderJobListItem } from "../api/client";

export interface PersistedChatMessage {
  id: string;
  role: "ai" | "user";
  text: string;
  imageUrl?: string | null;
  jobId?: string;
  isError?: boolean;
}

const STORAGE_PREFIX = "plan-web:render-chat:";
const MAX_PERSISTED_MESSAGES = 60;

/** 是否有后台进行中的 AI 出图任务（供左侧导航「会话」图标展示脉冲指示点）。 */
export const hasActiveRenderJobs = ref(false);

export function isJobInFlight(status?: string | null): boolean {
  return status === "QUEUED" || status === "RENDERING";
}

export function syncActiveRenderFlag(jobs: readonly RenderJobListItem[]): void {
  hasActiveRenderJobs.value = jobs.some((j) => isJobInFlight(j.status));
}

function storageKey(planId: string | null | undefined): string | null {
  if (!planId) return null;
  return `${STORAGE_PREFIX}${planId}`;
}

export function loadPersistedChat(planId: string | null | undefined): PersistedChatMessage[] | null {
  const key = storageKey(planId);
  if (!key) return null;
  try {
    const raw = window.sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed) || parsed.length === 0) return null;
    return parsed.filter(
      (item): item is PersistedChatMessage =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as PersistedChatMessage).id === "string" &&
        ((item as PersistedChatMessage).role === "ai" || (item as PersistedChatMessage).role === "user") &&
        typeof (item as PersistedChatMessage).text === "string",
    );
  } catch {
    return null;
  }
}

export function savePersistedChat(
  planId: string | null | undefined,
  messages: readonly PersistedChatMessage[],
): void {
  const key = storageKey(planId);
  if (!key) return;
  try {
    const trimmed = messages.slice(-MAX_PERSISTED_MESSAGES).map((m) => ({
      id: m.id,
      role: m.role,
      text: m.text,
      imageUrl: m.imageUrl ?? null,
      jobId: m.jobId,
      isError: m.isError,
    }));
    window.sessionStorage.setItem(key, JSON.stringify(trimmed));
  } catch {
    // 忽略隐私模式或配额不足
  }
}
