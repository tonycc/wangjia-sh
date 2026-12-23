<template>
  <svg class="glyph" viewBox="-2 -2 104 104" fill="none" stroke="currentColor" stroke-width="9.5" stroke-linejoin="miter" stroke-miterlimit="6" aria-hidden="true">
    <path v-for="(d, index) in GLYPHS[char]" :key="index" :d="d" pathLength="1" :style="{ '--n': index }" />
  </svg>
</template>

<script lang="ts">
/** 首页大字：横平竖直、等宽，像户型图里的墙。各平台一致，不依赖字体。 */
const HAND = ["M2 28H42", "M24 4V94H8", "M2 66L42 54"];
export const GLYPHS: Record<string, string[]> = {
  找: [...HAND, "M48 38H98", "M66 4V34C66 62 76 82 97 94V74", "M94 54C84 74 70 86 48 94", "M82 8L94 22"],
  摆: [...HAND, "M50 8H96V34H50V3.3", "M65 8V34", "M81 8V34", "M54 48H92", "M73 38V64", "M46 64H100", "M66 64L56 90H88", "M80 74L95 95"],
  拆: [...HAND, "M94 8L56 16V50C56 70 53 84 46 94", "M56 42H100", "M80 42V97", "M64 58L94 76"],
  换: [...HAND, "M62 2L48 24", "M57 12H84L74 28", "M54 60V30H94V60", "M46 60H100", "M74 30V56C74 74 64 86 46 94", "M76 62C80 78 88 88 100 94"],
  看: ["M86 6L22 11", "M16 25H88", "M2 41H98", "M50 8C46 44 32 66 4 82", "M36 98V54H86V98", "M36 68H86", "M36 81H86", "M31 94H91"],
  存: ["M2 20H98", "M46 2C40 32 26 50 2 62", "M26 42V98", "M46 38H88L70 54", "M70 50V93H54", "M40 66H99"],
  家: ["M50 0V16", "M7 36V16H93V36", "M22 33H80", "M56 33C46 46 32 52 12 58", "M38 45C60 56 64 74 58 93H44", "M52 56C42 66 28 72 8 77", "M58 71C46 82 30 90 6 95", "M88 46L66 59", "M64 58C70 76 80 88 97 95"],
  自: ["M53 0L41 19", "M7 98V19H91V98", "M7 44H91", "M7 68H91", "M7 92H91"],
  己: ["M10 11H84V54", "M84 49H16V92H95V72"],
  设: ["M10 5L22 19", "M2 37H23V89L39 76", "M55 3V24C55 37 50 45 41 51", "M50 8H83V41H99", "M44 60H89C81 79 63 90 41 96", "M53 62C62 79 78 90 99 96"],
  计: ["M10 5L22 19", "M2 37H23V89L39 76", "M43 40H99", "M72 3V98"],
};
</script>

<script setup lang="ts">
defineProps<{ char: string }>();
</script>

<style scoped>
.glyph { display: block; overflow: visible; }
</style>
