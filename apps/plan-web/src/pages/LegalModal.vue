<template>
  <Modal :title="TITLES[kind]" @close="$emit('close')"><p>正文待提供。</p></Modal>
</template>

<script lang="ts">
export type LegalKind = "terms" | "privacy";
const TITLES: Record<LegalKind, string> = { terms: "用户协议", privacy: "隐私政策" };
</script>

<script setup lang="ts">
import Modal from "../ui/Modal.vue";

defineProps<{ kind: LegalKind }>();
defineEmits<{ close: [] }>();
</script>
