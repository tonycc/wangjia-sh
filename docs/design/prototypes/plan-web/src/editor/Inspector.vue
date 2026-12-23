<template>
  <div class="inspector">
    <template v-if="item">
      <header v-if="!section">
        <h2>{{ item.label }}</h2>
        <button class="icon-btn" aria-label="关闭" @click="$emit('close')"><Icon name="close" /></button>
      </header>
      <p v-if="item.issue && section !== 'replace'" class="issue"><Icon name="warn" :size="17" />{{ item.issue }}</p>
      <div v-if="!section && !item.virtual" class="actions">
        <button v-if="!item.wallMounted" @click="$emit('rotate')"><Icon name="rotate" />旋转</button>
        <button @click="$emit('duplicate')"><Icon name="copy" />复制</button>
        <button @click="$emit('remove')"><Icon name="trash" />删除</button>
      </div>
      <div v-if="section !== 'replace' && !item.virtual" class="block">
        <Stepper label="宽" :model-value="item.width" :min="min.width" @update:model-value="resize({ width: $event })" />
        <Stepper v-if="!item.wallMounted" label="深" :model-value="item.depth" :min="min.depth" @update:model-value="resize({ depth: $event })" />
        <Stepper v-if="item.wallMounted" label="高" :model-value="item.height" :min="10" :max="3000" @update:model-value="resize({ height: $event })" />
        <Stepper v-if="item.wallMounted" label="离地" :model-value="item.elevation" :max="3000" @update:model-value="edit(() => draft.kernel.setElevation(item!.id, $event))" />
        <Stepper v-if="!item.wallMounted" label="角度" :model-value="angle" :min="0" :max="359" :step="15" @update:model-value="edit(() => draft.kernel.rotate(item!.id, $event - angle))" />
        <div v-if="sizes.length > 1" class="chips">
          <button v-for="size in sizes" :key="`${size.width}x${size.depth}`" class="chip" :class="{ on: size.width === item.width && size.depth === item.depth }" @click="edit(() => draft.kernel.setSize(item!.id, size.width, size.depth, size.height))">{{ size.width }}×{{ size.depth }}</button>
        </div>
      </div>
      <div v-if="section !== 'size'" class="swap">
        <div class="segment">
          <button :class="{ on: !all }" @click="all = false">同类款式</button>
          <button :class="{ on: all }" @click="all = true">全部家具</button>
        </div>
        <EntryGrid :entries="candidates" :active="current" @pick="$emit('replace', $event)" />
      </div>
    </template>

    <template v-else-if="wall">
      <header v-if="!section">
        <h2>{{ wallLabel(wall.structure) }}</h2>
        <button class="icon-btn" aria-label="关闭" @click="$emit('close')"><Icon name="close" /></button>
      </header>
      <div class="block">
        <p class="length">长 {{ wall.length }} mm</p>
        <div class="chips">
          <button v-for="type in WALL_TYPES" :key="type.value" class="chip" :class="{ on: wall.structure === type.value }" @click="editWall({ structure: type.value })">{{ type.label }}</button>
        </div>
        <template v-if="wall.structure !== 'virtual'">
          <Stepper label="厚" :model-value="wall.thickness" :min="50" :max="1000" :step="10" @update:model-value="editWall({ thickness: $event })" />
          <Stepper label="高" :model-value="wall.top" :min="500" :max="6000" :step="100" @update:model-value="editWall({ top: $event })" />
        </template>
        <button v-if="!section" class="btn danger-line wide" @click="$emit('remove')"><Icon name="trash" :size="18" />拆除</button>
      </div>
    </template>

    <template v-else-if="room">
      <header v-if="!section">
        <h2>{{ room.name }}</h2>
        <button class="icon-btn" aria-label="关闭" @click="$emit('close')"><Icon name="close" /></button>
      </header>
      <div class="block room">
        <h3 v-if="!section">空间</h3>
        <div v-if="section !== 'finish'" class="chips">
          <button v-for="option in names" :key="option.label" class="chip" :class="{ on: option.label === room.name }" @click="edit(() => draft.kernel.renameRoom(room!.id, option.label, option.type), true)">{{ option.label }}</button>
        </div>
        <h3 v-if="!section">墙面</h3>
        <div v-if="section !== 'name'" class="finishes">
          <button v-for="finish in finishes" :key="finish.label" :class="{ on: finish.id === room.finish }" :aria-pressed="finish.id === room.finish" @click="edit(() => draft.kernel.setRoomWall(room!.id, finish.id))">
            <i :style="{ background: finish.color }" />{{ finish.label }}
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { wallMaterialOf, wallMaterials, type WallUpdatePatch } from "@tonycc/plan-editor";
import type { FurnitureCatalogEntry } from "@plan-editor-vue/furnitureCatalog";
import { normalizeAngle } from "@plan-editor-vue/furnitureRotation";
import { ROOM_NAME_OPTIONS } from "@plan-editor-vue/roomOptions";
import type { PlanDraft } from "../draft";
import Icon from "../ui/Icon.vue";
import EntryGrid from "./EntryGrid.vue";
import Stepper from "./Stepper.vue";
import { WALL_TYPES, wallLabel, type Selection } from "./types";

export interface SelectedItem {
  id: string;
  label: string;
  categoryId: string;
  presetId: string;
  width: number;
  depth: number;
  height: number;
  elevation: number;
  rotation: number;
  wallMounted: boolean;
  /** 窗户自带的窗帘：只能更换，换款后才成为家具。 */
  virtual: boolean;
  issue: string;
}
export type Section = "size" | "replace" | "name" | "finish" | "wall";

const props = defineProps<{
  draft: PlanDraft;
  revision: number;
  selection: Selection;
  item: SelectedItem | null;
  entries: FurnitureCatalogEntry[];
  /** 手机上每个抽屉只显示一类设置。 */
  section?: Section;
  edit: (run: () => unknown, structural?: boolean) => boolean;
}>();
const emit = defineEmits<{ close: []; rotate: []; duplicate: []; remove: []; replace: [entry: FurnitureCatalogEntry]; "select-wall": [id: string] }>();

const all = ref(false);
const angle = computed(() => normalizeAngle(props.item?.rotation ?? 0));
const min = computed(() => {
  void props.revision;
  return props.item && !props.item.virtual ? props.draft.kernel.minSize(props.item.id) : { width: 0, depth: 0 };
});
const sizes = computed(() => {
  void props.revision;
  return props.item && !props.item.virtual ? props.draft.kernel.sizeOptions(props.item.id) : [];
});
const candidates = computed(() => props.entries.filter((entry) => all.value || entry.semanticCategory === props.item?.categoryId));
const current = computed(() => props.entries.find((entry) => entry.presetId === props.item?.presetId && entry.semanticCategory === props.item?.categoryId)?.id ?? null);

/** 落地家具改一边时另一边等比变化，墙饰的宽和高各自调整。 */
function resize(next: { width?: number; depth?: number; height?: number }) {
  const item = props.item!;
  props.edit(() => {
    if (item.wallMounted) return props.draft.kernel.setSize(item.id, next.width ?? item.width, item.depth, next.height ?? item.height);
    const factor = next.width ? next.width / item.width : next.depth! / item.depth;
    return props.draft.kernel.scaleTo(item.id, item.width * factor, item.depth * factor);
  });
}

const wall = computed(() => {
  void props.revision;
  if (props.selection?.kind !== "wall") return null;
  const { walls, nodes } = props.draft.document;
  const target = walls[props.selection.id];
  if (!target) return null;
  const a = nodes[target.a];
  const b = nodes[target.b];
  return { ...target, id: props.selection.id, length: Math.round(Math.hypot(b.x - a.x, b.y - a.y)) };
});
function editWall(patch: WallUpdatePatch) {
  let next: string | null = null;
  if (props.edit(() => (next = props.draft.kernel.updateWall(wall.value!.id, patch)), true) && next) emit("select-wall", next);
}

const finishes = [{ id: null, label: "默认", color: "#ebe7df" }, ...wallMaterials];
const names = computed(() => ROOM_NAME_OPTIONS.filter((option) => option.type !== "unknown"));
const room = computed(() => {
  void props.revision;
  if (props.selection?.kind !== "room") return null;
  const target = props.draft.document.rooms[props.selection.id];
  return target ? { id: props.selection.id, name: target.name, finish: wallMaterialOf(target)?.id ?? null } : null;
});
</script>

<style scoped>
.inspector { display: flex; flex: 1; flex-direction: column; gap: 14px; min-height: 0; }
header { display: flex; flex: none; align-items: center; justify-content: space-between; padding: 12px 10px 0 16px; }
h2 { overflow: hidden; font-size: 17px; text-overflow: ellipsis; white-space: nowrap; }
h3 { margin-top: 6px; font-size: 14px; }
.issue { display: flex; align-items: center; gap: 7px; margin: 0 16px; padding: 8px 11px; border-radius: 9px; background: #fbeaea; color: var(--danger); font-size: 14px; }
.actions { display: flex; flex: none; gap: 6px; padding: 0 16px; }
.actions button { display: grid; flex: 1; justify-items: center; gap: 3px; padding: 8px 0; border-radius: 10px; background: var(--paper); font-size: 13px; }
.actions button:hover { background: var(--line); color: var(--ink); }
.block { display: grid; flex: none; gap: 6px; padding: 0 16px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; padding-top: 2px; }
.block > .btn { margin: 8px 0 18px; }
.length { font-size: 14px; }
.swap { display: flex; flex: 1; flex-direction: column; gap: 10px; min-height: 180px; padding-top: 14px; border-top: 1px solid var(--line); }
.swap .segment { margin: 0 16px; }
.swap .segment button { flex: 1; }
.room { flex: 1; align-content: start; gap: 10px; overflow-y: auto; padding-bottom: 18px; }
.finishes { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.finishes button { display: flex; align-items: center; gap: 9px; height: 46px; padding: 0 8px; border: 1.5px solid var(--line); border-radius: 10px; font-size: 13px; text-align: left; }
.finishes button.on { border-color: var(--accent); background: var(--tint); }
.finishes i { flex: none; width: 28px; height: 28px; border-radius: 6px; box-shadow: inset 0 0 0 1px rgba(44, 38, 32, 0.1); }
@media (max-width: 767px) {
  .block { padding-bottom: 14px; }
  .chip { height: 38px; padding: 0 15px; border-radius: 19px; }
  .swap { padding-top: 0; border-top: 0; }
}
</style>
