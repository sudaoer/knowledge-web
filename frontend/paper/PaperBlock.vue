<script setup lang="ts">
// 论文块布局改编自 PDF2HTML frontend/PaperBlock.vue，提交 1c8c344476fc26bca4aa61ddebb56a514cff1733。
// Copyright (c) 2026 sudaoer；MIT 许可全文见 ./LICENSE.pdf2html。
import { computed } from "vue";
import AnchoredText from "./AnchoredText.vue";
import { renderAlgorithm, renderEquation, renderRich } from "./rendering";
import type { DocumentBlock, Language, ReaderMode, TargetField } from "./types";

const props = defineProps<{
  block: DocumentBlock; mode: ReaderMode; paperId: string;
  translations: Record<string, string>; media: Record<string, string>;
  mediaHashes: Record<string, string>; annotationCount: number;
}>();
const emit = defineEmits<{
  openImage: [src: string, alt: string];
  annotate: [blockId: string, field: TargetField, language: Language];
  showAnnotations: [blockId: string];
}>();
const languages: Language[] = ["zh-CN", "en"];
const translated = (field: "source" | "caption" | "footnote", language: Language): string => {
  const source = field === "source" ? props.block.source : field === "caption" ? props.block.caption_source : props.block.footnote_source;
  const id = field === "source" ? props.block.segment_id : field === "caption" ? props.block.caption_segment_id : props.block.footnote_segment_id;
  return language === "en" ? source : props.translations[id] ?? "";
};
const visible = (language: Language): boolean => props.mode === "bilingual" || props.mode === language;
const pages = computed(() => {
  const raw = props.block.extra.origin_pages;
  const values = Array.isArray(raw) && raw.length ? raw.map(Number).filter(Number.isFinite) : [props.block.page];
  const first = Math.min(...values) + 1;
  const last = Math.max(...values) + 1;
  return first === last ? `原文第 ${first} 页` : `原文第 ${first}–${last} 页`;
});
const heading = computed(() => `h${Math.min(6, Math.max(2, props.block.level || 2))}`);
const figure = computed(() => props.block.kind === "figure" || props.block.kind === "figure_group");
const imageIdentity = computed(() => [props.block.asset, ...props.block.members.map((member) => member.asset)].map((asset) => props.mediaHashes[asset] || asset).join(":"));
const asset = (value: string): string => props.media[value] ? `/papers/${encodeURIComponent(props.paperId)}/${props.media[value].split("/").map(encodeURIComponent).join("/")}` : "";
const blockLanguage = computed<Language>(() => props.block.kind === "equation" || figure.value ? "en" : props.mode === "zh-CN" && translated("source", "zh-CN") ? "zh-CN" : "en");
</script>

<template>
  <section
    :id="`block-${block.id}`" class="paper-block" :class="[`kind-${block.kind}`, `level-${block.level}`]"
    :data-paper-block="block.id" :data-page="block.page + 1"
  >
    <div v-if="block.kind === 'heading'" class="heading-pair">
      <component :is="heading" v-for="language in languages" v-show="visible(language) && translated('source', language)" :key="language">
        <AnchoredText :block-id="block.id" field="source" :language="language" :html="renderRich(translated('source', language))" />
      </component>
    </div>
    <template v-else-if="figure">
      <div class="figure-members" :class="`layout-${block.layout}`">
        <template v-if="block.kind === 'figure_group'">
          <div v-for="member in block.members" :key="member.id" class="figure-member">
            <button class="figure-open" type="button" @click="emit('openImage', asset(member.asset), `论文子图 ${member.label}`)">
              <img :src="asset(member.asset)" :alt="`论文子图 ${member.label}`" loading="lazy">
            </button>
            <span>{{ member.label }}</span>
          </div>
        </template>
        <button v-else-if="block.asset" class="figure-open" type="button" @click="emit('openImage', asset(block.asset), `论文图，${pages}`)">
          <img :src="asset(block.asset)" :alt="`论文图，${pages}`" loading="lazy">
        </button>
      </div>
      <div data-anchor-region data-block-only :data-block-id="block.id" data-field="source" data-language="en" :data-content-identity="imageIdentity" class="figure-identity">
        {{ block.caption_source || `论文图，${pages}` }}
      </div>
    </template>
    <div v-else-if="block.kind === 'equation'" class="equation-scroll">
      <AnchoredText :block-id="block.id" field="source" language="en" :html="renderEquation(block.source)" />
    </div>
    <div v-else-if="block.kind === 'code'" class="code-scroll">
      <pre data-anchor-region :data-block-id="block.id" data-field="source" data-language="en"><code>{{ block.source }}</code></pre>
    </div>
    <div v-else-if="block.kind === 'algorithm'" class="algorithm-text">
      <p v-if="mode === 'zh-CN' && !translated('source', 'zh-CN')" class="translation-missing" data-anchor-ignore>本段暂无译文</p>
      <AnchoredText v-for="language in languages" :key="language" :block-id="block.id" field="source" :language="language" :visible="visible(language) && !!translated('source', language)" :html="renderAlgorithm(translated('source', language))" />
    </div>
    <AnchoredText v-else-if="block.kind === 'reference'" :block-id="block.id" field="source" language="en" :html="renderRich(block.source)" />
    <template v-else>
      <p v-if="mode === 'zh-CN' && !translated('source', 'zh-CN')" class="translation-missing" data-anchor-ignore>本段暂无译文</p>
      <div v-for="language in languages" v-show="visible(language) && translated('source', language)" :key="language" :class="block.kind === 'table' ? 'table-scroll' : ''">
        <AnchoredText :block-id="block.id" field="source" :language="language" :html="renderRich(translated('source', language), block.kind === 'table')" />
      </div>
    </template>
    <div v-if="block.caption_source" class="block-caption">
      <AnchoredText v-for="language in languages" :key="language" :block-id="block.id" field="caption" :language="language" :visible="visible(language)" :html="renderRich(translated('caption', language))" />
    </div>
    <div v-if="block.footnote_source" class="block-footnote">
      <AnchoredText v-for="language in languages" :key="language" :block-id="block.id" field="footnote" :language="language" :visible="visible(language)" :html="renderRich(translated('footnote', language))" />
    </div>
    <div v-if="figure || ['table', 'equation', 'algorithm'].includes(block.kind) || annotationCount" class="block-tools" data-anchor-ignore>
      <button v-if="figure || ['table', 'equation', 'algorithm'].includes(block.kind)" type="button" @click="emit('annotate', block.id, 'source', blockLanguage)">整块批注</button>
      <button v-if="annotationCount" type="button" class="annotation-count" @click="emit('showAnnotations', block.id)">{{ annotationCount }} 条批注</button>
    </div>
  </section>
</template>

<style scoped>
.algorithm-text { max-width: 100%; overflow-x: auto; border-block: 1px solid var(--line); padding-block: .6em; }
.algorithm-text :deep(.anchor-text + .anchor-text) { margin-top: .8em; }
.algorithm-text :deep(.algorithm-line) { min-height: 1.6em; overflow-wrap: anywhere; }
.algorithm-text :deep(.katex) { white-space: nowrap; }
</style>
