import { defineStore } from "pinia";
import { ref, computed } from "vue";
import {
  authLogin,
  authRefresh,
  authLogout,
  authSelectTenant,
  authSwitchEntry,
  clearTokens,
  getAccessToken,
  getRefreshToken,
  setTokens,
  setOnUnauthorized,
  setOnTokensRefreshed,
  type LoginRequest,
  type LoginResponse,
  type SwitchEntryRequest,
} from "../api/client";

export const useAuthStore = defineStore("auth", () => {
  const accessToken = ref<string | null>(getAccessToken());
  const refreshToken = ref<string | null>(getRefreshToken());
  const lastLoginResponse = ref<LoginResponse | null>(null);
  const isRefreshing = ref(false);

  const isAuthenticated = computed(() => Boolean(accessToken.value));
  const subject = computed(() => lastLoginResponse.value?.subject ?? null);

  setOnTokensRefreshed((resp) => {
    persistTokens(resp.access_token, resp.refresh_token);
    lastLoginResponse.value = resp;
  });

  setOnUnauthorized(() => {
    if (!isRefreshing.value) clearAuth();
  });

  function persistTokens(access: string, refresh: string) {
    accessToken.value = access;
    refreshToken.value = refresh;
    setTokens(access, refresh);
  }

  function clearAuth() {
    accessToken.value = null;
    refreshToken.value = null;
    lastLoginResponse.value = null;
    clearTokens();
  }

  async function login(request: LoginRequest): Promise<LoginResponse> {
    const resp = await authLogin(request);
    persistTokens(resp.access_token, resp.refresh_token);
    lastLoginResponse.value = resp;
    return resp;
  }

  async function doRefresh(): Promise<LoginResponse | null> {
    const stored = getRefreshToken();
    if (!stored) {
      clearAuth();
      return null;
    }
    if (isRefreshing.value) return lastLoginResponse.value;
    isRefreshing.value = true;
    try {
      const resp = await authRefresh(stored);
      persistTokens(resp.access_token, resp.refresh_token);
      lastLoginResponse.value = resp;
      return resp;
    } catch {
      clearAuth();
      return null;
    } finally {
      isRefreshing.value = false;
    }
  }

  async function logout(): Promise<void> {
    try {
      await authLogout();
    } catch {
      // Ignore errors during logout
    }
    clearAuth();
  }

  async function selectTenant(tenantId: string): Promise<LoginResponse> {
    const resp = await authSelectTenant(tenantId);
    persistTokens(resp.access_token, resp.refresh_token);
    lastLoginResponse.value = resp;
    return resp;
  }

  async function switchEntry(request: SwitchEntryRequest): Promise<LoginResponse> {
    const resp = await authSwitchEntry(request);
    persistTokens(resp.access_token, resp.refresh_token);
    lastLoginResponse.value = resp;
    return resp;
  }

  return {
    accessToken,
    refreshToken,
    lastLoginResponse,
    isAuthenticated,
    subject,
    login,
    doRefresh,
    logout,
    selectTenant,
    switchEntry,
    clearAuth,
  };
});
