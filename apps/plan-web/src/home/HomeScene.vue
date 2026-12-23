<template>
  <PlanScene3D
    showcase
    :scene-data="story.list[stage]"
    :selected-id="null"
    :selected-wall-room-id="null"
    :placing="null"
    :move-target="() => null"
    :place-at="() => null"
    :wall-mount-at="() => null"
    @ready="prepare"
  />
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from "vue";
import { PlanScene3D, type SceneView } from "@tonycc/plan-editor-vue/showcase";
import { createStory, type Story } from "./story";

const props = defineProps<{ still: boolean }>();
const emit = defineEmits<{ ready: [story: Story] }>();

const story = createStory(props.still);
/** 只在开场准备时变化，用来逐个搭好房子的状态。 */
const stage = ref(0);
let alive = true;

async function prepare(view: SceneView) {
  story.attach(view);
  await story.prepare(async (index) => {
    stage.value = index;
    await nextTick();
    // 每搭好一个状态就让出主线程，开场期间页面仍能滚动和点按。
    await new Promise((resolve) => setTimeout(resolve));
  });
  if (alive) emit("ready", story);
}
onBeforeUnmount(() => {
  alive = false;
  story.dispose();
});
</script>
