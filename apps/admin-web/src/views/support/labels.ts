import type { SupportMessage, SupportRoleLabel } from "../../api/client";

export function supportStatusLabel(status: string): string {
  if (status === "pending") return "待回复";
  if (status === "replied") return "已回复";
  if (status === "closed") return "已关闭";
  return status;
}

export function supportStatusClass(status: string): string {
  if (status === "pending") return "pending";
  if (status === "replied") return "processing";
  if (status === "closed") return "closed";
  return "";
}

export function formatSupportTime(value?: string | null): string {
  if (!value) return "—";
  return value.replace("T", " ").slice(0, 16);
}

export function roleLabel(roles: SupportRoleLabel[]): string {
  return roles.map((role) => role.name).filter(Boolean).join("、") || "未分配角色";
}

export function latestUserMessage(messages: SupportMessage[]): string {
  const latest = [...messages].reverse().find((message) => message.author_kind === "user");
  return latest?.body ?? "";
}
