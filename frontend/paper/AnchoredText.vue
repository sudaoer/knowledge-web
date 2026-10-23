<script setup lang="ts">
import type { Language, TargetField } from "./types";
withDefaults(defineProps<{ blockId: string; field: TargetField; language: Language; html: string; visible?: boolean }>(), { visible: true });
</script>

<template>
  <div
    v-show="visible !== false"
    class="anchor-text"
    :class="language === 'en' ? 'text-en' : 'text-zh'"
    :lang="language"
    data-anchor-region
    :data-block-id="blockId"
    :data-field="field"
    :data-language="language"
    v-html="html"
  />
</template>
