import { defineStore } from "pinia";
import { ref, computed } from "vue";
import { getIdentityMe, type MeResponse } from "../api/client";
import { useAuthStore } from "./auth";

export const useIdentityStore = defineStore("identity", () => {
  const me = ref<MeResponse | null>(null);
  const loading = ref(false);
  let latestLoadRequest = 0;

  const identityUserId = computed(() => me.value?.identity_user_id ?? null);
  const subjectScope = computed(() => me.value?.subject_scope ?? null);
  const tenant = computed(() => me.value?.tenant ?? null);
  const tenantId = computed(() => me.value?.tenant?.id ?? null);
  const permissions = computed(() => me.value?.permissions ?? []);
  const roles = computed(() => me.value?.roles ?? []);
  const modulesEnabled = computed(() => me.value?.modules_enabled ?? []);
  const clientId = computed(() => me.value?.client_id ?? null);
  const isPlatform = computed(() => subjectScope.value === "platform");
  const isTenant = computed(() => subjectScope.value === "tenant");

  function hasPermission(code: string): boolean {
    return permissions.value.includes(code);
  }

  function hasAnyPermission(...codes: string[]): boolean {
    return codes.some((c) => permissions.value.includes(c));
  }

  function hasModule(code: string): boolean {
    return modulesEnabled.value.includes(code);
  }

  function hasAnyModule(...codes: string[]): boolean {
    return codes.some((c) => modulesEnabled.value.includes(c));
  }

  async function loadIdentity(): Promise<MeResponse | null> {
    const auth = useAuthStore();
    if (!auth.isAuthenticated) {
      me.value = null;
      return null;
    }
    const requestId = ++latestLoadRequest;
    loading.value = true;
    try {
      const resp = await getIdentityMe();
      if (requestId === latestLoadRequest) {
        me.value = resp;
      }
      return resp;
    } catch {
      if (requestId === latestLoadRequest) {
        me.value = null;
      }
      return null;
    } finally {
      if (requestId === latestLoadRequest) {
        loading.value = false;
      }
    }
  }

  function clearIdentity() {
    me.value = null;
  }

  return {
    me,
    loading,
    identityUserId,
    subjectScope,
    tenant,
    tenantId,
    permissions,
    roles,
    modulesEnabled,
    clientId,
    isPlatform,
    isTenant,
    hasPermission,
    hasAnyPermission,
    hasModule,
    hasAnyModule,
    loadIdentity,
    clearIdentity,
  };
});
