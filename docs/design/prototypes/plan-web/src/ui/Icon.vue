<template>
  <svg viewBox="0 0 24 24" :width="size" :height="size" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path v-for="d in ICONS[name]" :key="d" :d="d" />
  </svg>
</template>

<script lang="ts">
export const ICONS = {
  back: ["M15 5l-7 7 7 7"],
  down: ["M6 9l6 6 6-6"],
  undo: ["M9 14L4 9l5-5", "M4 9h10a6 6 0 0 1 0 12h-3"],
  redo: ["M15 14l5-5-5-5", "M20 9H10a6 6 0 0 0 0 12h3"],
  plus: ["M12 5v14", "M5 12h14"],
  minus: ["M5 12h14"],
  fit: ["M4 9V4h5", "M20 9V4h-5", "M4 15v5h5", "M20 15v5h-5"],
  rotate: ["M20 12a8 8 0 1 1-2.6-5.9L20 8.5", "M20 3.5v5h-5"],
  copy: ["M9 9h11v11H9z", "M5 15H4V4h11v1"],
  trash: ["M4 7h16", "M9 7V4h6v3", "M6.5 7l1 13h9l1-13", "M10 11v5", "M14 11v5"],
  swap: ["M4 8h14l-3.5-3.5", "M20 16H6l3.5 3.5"],
  size: ["M4 20L20 4", "M13 4h7v7", "M11 20H4v-7"],
  search: ["M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z", "M20 20l-4-4"],
  more: ["M5.5 12h.01", "M12 12h.01", "M18.5 12h.01"],
  close: ["M6 6l12 12", "M18 6L6 18"],
  check: ["M5 12.5l4.5 4.5L19 7.5"],
  user: ["M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M4.5 20c1-4 4-6 7.5-6s6.5 2 7.5 6"],
  sofa: ["M5 11V8a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v3", "M3 13a2 2 0 0 1 4 0v2h10v-2a2 2 0 0 1 4 0v5H3z", "M6 18v2", "M18 18v2"],
  wall: ["M4 5h16v14H4z", "M4 9.7h16", "M4 14.3h16", "M12 5v4.7", "M8 9.7v4.6", "M16 9.7v4.6", "M12 14.3V19"],
  pen: ["M4 20l1-4L16.5 4.5l3 3L8 19z", "M14 7l3 3"],
  warn: ["M12 4l9 16H3z", "M12 10v4", "M12 17h.01"],
  pin: ["M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21z", "M12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z"],
  spark: ["M12 3l1.9 5.6L19.5 10.5l-5.6 1.9L12 18l-1.9-5.6L4.5 10.5l5.6-1.9z", "M19 3v3", "M17.5 4.5h3"],
  camera: ["M4 7h3l2-2h6l2 2h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z", "M12 16a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z"],
  gallery: ["M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z", "M4 16l4.5-4.5 3.5 3.5 2.5-2.5L20 18", "M9 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z"],
  compare: ["M12 3v18", "M8 8l-4 4 4 4", "M16 8l4 4-4 4"],
  phone: ["M6.5 4h3l1.5 4-2 1.5a11 11 0 0 0 5.5 5.5L16 13l4 1.5v3a2 2 0 0 1-2 2A14 14 0 0 1 4.5 6a2 2 0 0 1 2-2z"],
  refresh: ["M20 11a8 8 0 1 0 2 5.3", "M20 4v7h-7"],
  send: ["M21 3L10 14", "M21 3l-7 18-4-7-7-4z"],
} as const;
export type IconName = keyof typeof ICONS;
</script>

<script setup lang="ts">
withDefaults(defineProps<{ name: IconName; size?: number }>(), { size: 20 });
</script>
