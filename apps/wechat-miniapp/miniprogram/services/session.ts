import type { components } from "../../../../packages/api-client/src/generated/schema";

type GeneratedAuthSession = components["schemas"]["AuthSession"];

export type AuthSession = GeneratedAuthSession & {
  phone?: string | null;
};

const SESSION_STORAGE_KEY = "ai-interior-session";
const SESSION_TTL_MS = 7 * 24 * 60 * 60 * 1000;

type StoredAuthSession = AuthSession & {
  saved_at?: number;
};

function readStorage<TValue>(key: string): TValue | null {
  try {
    const value = wx.getStorageSync(key) as TValue | "";
    return value === "" ? null : value;
  } catch {
    return null;
  }
}

function writeStorage<TValue>(key: string, value: TValue): void {
  wx.setStorageSync(key, value);
}

export function isSessionExpired(session: AuthSession | StoredAuthSession): boolean {
  const savedAt = "saved_at" in session ? session.saved_at : undefined;

  if (typeof savedAt !== "number") {
    return false;
  }

  return Date.now() - savedAt > SESSION_TTL_MS;
}

export function getSession(): AuthSession | null {
  const session = readStorage<StoredAuthSession>(SESSION_STORAGE_KEY);

  if (!session) {
    return null;
  }

  if (isSessionExpired(session)) {
    clearSession();
    return null;
  }

  return session;
}

export function saveSession(session: AuthSession): void {
  writeStorage<StoredAuthSession>(SESSION_STORAGE_KEY, {
    ...session,
    saved_at: Date.now(),
  });
}

export function saveSessionPhone(phone: string | null): void {
  const session = readStorage<StoredAuthSession>(SESSION_STORAGE_KEY);

  if (!session) {
    return;
  }

  writeStorage<StoredAuthSession>(SESSION_STORAGE_KEY, {
    ...session,
    phone,
    phone_bound: Boolean(phone) || session.phone_bound,
    saved_at: session.saved_at ?? Date.now(),
  });
}

export function clearSession(): void {
  wx.removeStorageSync(SESSION_STORAGE_KEY);
}

export function requireLogin(): AuthSession | null {
  const session = getSession();

  if (!session) {
    wx.redirectTo({ url: "/pages/login/index" });
    return null;
  }

  return session;
}

export function requirePhoneBound(): AuthSession | null {
  const session = requireLogin();

  if (!session) {
    return null;
  }

  if (!session.phone_bound) {
    wx.redirectTo({ url: "/pages/phone-bind/index" });
    return null;
  }

  return session;
}

export function guardProtectedPage(options: { requirePhoneBound?: boolean } = {}): boolean {
  const session = options.requirePhoneBound ? requirePhoneBound() : requireLogin();
  return session !== null;
}
