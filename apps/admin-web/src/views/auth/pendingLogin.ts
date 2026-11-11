import type { LoginRole } from "./loginRoles";

export interface PendingLogin {
  account: string;
  password: string;
  returnPath: string;
  entryRole?: LoginRole["code"];
}

let pending: PendingLogin | null = null;

export function stashPendingLogin(value: PendingLogin) {
  pending = value;
}

export function takePendingLogin(): PendingLogin | null {
  const value = pending;
  pending = null;
  return value;
}
