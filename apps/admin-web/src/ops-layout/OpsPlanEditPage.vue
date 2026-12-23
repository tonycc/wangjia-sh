<template>
  <section class="ops-page plan-edit-page" v-loading="loading" element-loading-text="正在生成布局…">
    <el-alert
      v-if="loadError"
      class="load-error"
      :title="loadError"
      type="error"
      show-icon
      @close="loadError = ''"
    />
    <PlanEditor
      v-if="draft"
      :draft="draft"
      :title="planName"
      :hint="dispositionText"
      :catalog="catalog"
      :revision="revision"
      :saving="saving"
      :message="message"
      block-invalid-save
      @save="save"
      @refresh-catalog="refreshCatalog"
    />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, shallowRef } from "vue";
import { useRoute, useRouter } from "vue-router";
import type { LayoutDraft } from "@tonycc/plan-editor";
import { PlanEditor } from "@tonycc/plan-editor-vue";
import { ApiClientError, getErrorMessage } from "../api/client";
import { fetchPublishedPlanFurnitureCatalog, type PlanFurnitureCatalogResponse } from "../api/planFurniture";
import { createDraftFromSession, preparePlanSession, saveLayout } from "./client";
import { clearPlanSession, putPlanSession, readPlanSession, writePlanSession } from "./handoff";

const route = useRoute();
const router = useRouter();
const loading = ref(true);
const loadError = ref("");
const saving = ref(false);
const message = shallowRef<{ type: "success" | "error"; text: string }>();
const draft = ref<LayoutDraft | null>(null);
const planName = ref("");
const revision = ref(0);
const handoffKey = ref("");
const catalog = shallowRef<PlanFurnitureCatalogResponse>({ items: [], assets_3d: [], url_expires_in_seconds: 900 });

const dispositionText = computed(() => {
  switch (draft.value?.seedDisposition) {
    case "applied":
      return "已载入运营保存的整套家具布局。保存后小程序将看到与当前画布一致的布局。";
    case "stale":
      return "已保存的布局与当前家具目录不一致，画布已改用自动布局。再次保存会覆盖为整套新布局。";
    case "unplaced":
      return "已保存的家具没有落在任何房间里，画布已改用自动布局。保存将写入当前整套布局。";
    default:
      return "还没有运营布局。当前为自动生成结果，保存后将整套房型布局固定给小程序使用。";
  }
});

async function bootstrap() {
  const key = typeof route.query.handoff === "string" ? route.query.handoff : "";
  handoffKey.value = key;
  let session = readPlanSession(key);
  const catalogRequest = refreshCatalog();
  try {
    if (!session) {
      const planRaw = typeof route.query.plan === "string" ? route.query.plan : "";
      if (!planRaw) throw new Error("缺少户型会话，请从列表重新打开。");
      session = await preparePlanSession(JSON.parse(decodeURIComponent(planRaw)));
      handoffKey.value = putPlanSession(session);
      await router.replace({
        path: "/supply/admin/plan-layouts/edit",
        query: { handoff: handoffKey.value },
      });
    }
    await catalogRequest;
    draft.value = createDraftFromSession(session);
    planName.value = `${session.plan.community_name} ${session.plan.name}`.trim();
  } catch (error) {
    loadError.value = getErrorMessage(error, "打开布局失败");
    clearPlanSession(key);
  } finally {
    loading.value = false;
  }
}

/** 获取失败时沿用现有目录。 */
async function refreshCatalog() {
  try {
    catalog.value = await fetchPublishedPlanFurnitureCatalog();
  } catch {
    // 家具目录不是打开布局的必要条件。
  }
}

async function save() {
  const current = draft.value;
  if (!current) return;
  saving.value = true;
  message.value = undefined;
  try {
    await saveLayout(current);
    // 保存会用服务端结果覆盖草稿。
    revision.value += 1;
    message.value = { type: "success", text: current.version === null ? "已清除运营布局。" : "布局已保存。" };
    const session = readPlanSession(handoffKey.value);
    if (session) {
      session.version = current.version;
      session.seed = current.seed();
      session.document = { ...current.document, furniture: {} };
      const nextRoomEdits: typeof session.roomEdits = {};
      for (const [id, room] of Object.entries(current.document.rooms)) {
        nextRoomEdits[id] = { name: room.name, type: room.type };
      }
      session.roomEdits = nextRoomEdits;
      writePlanSession(handoffKey.value, session);
    }
  } catch (error) {
    message.value = {
      type: "error",
      text: error instanceof ApiClientError && error.statusCode === 409
        ? "这份布局刚被别人保存，请关闭后从列表重新打开。"
        : getErrorMessage(error, "保存布局失败"),
    };
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void bootstrap();
});
</script>

<style scoped>
.plan-edit-page {
  position: relative;
  flex: 1;
  min-height: 0;
  height: 100%;
  gap: 0;
  overflow: hidden;
  background: var(--color-bg-base);
}

.load-error {
  position: absolute;
  top: 52px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 6;
  width: min(560px, calc(100% - 32px));
}
</style>
