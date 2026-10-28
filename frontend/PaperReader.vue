<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from "vue";
import { ApiError, request } from "./api";
import { useAppearance } from "./appearance";
import AnchoredText from "./paper/AnchoredText.vue";
import PaperBlock from "./paper/PaperBlock.vue";
import { collectRegions, makeTarget, rangeForTarget, regionVisible, resolveAnnotation, targetsFromRange, uuid, type Region, type TargetResolution } from "./paper/anchors";
import { blockAnchor, bodyBlocks } from "./paper/document";
import { annotationMarkdown } from "./paper/export";
import { renderRich } from "./paper/rendering";
import type { Annotation, AnnotationColor, AnnotationRecord, AnnotationTarget, Language, PaperBundle, PdfStatus, ReaderMode, TargetField } from "./paper/types";
import "katex/dist/katex.min.css";

const PdfViewer = defineAsyncComponent(() => import("./paper/PdfViewer.vue"));

const props = defineProps<{ paperId: string; initialLanguage?: string; annotationId?: string }>();
const emit = defineEmits<{ insertNote: [markdown: string, paperId: string]; navigate: [href: string] }>();
const readerRoot = ref<HTMLElement | null>(null);
const article = ref<HTMLElement | null>(null);
const scroller = ref<HTMLElement | null>(null);
const canvas = ref<HTMLElement | null>(null);
const bundle = shallowRef<PaperBundle | null>(null);
const records = ref<AnnotationRecord[]>([]);
const regions = shallowRef<Region[]>([]);
const loading = ref(true);
const loadedPaperId = ref("");
const loadError = ref("");
const panelError = ref("");
const message = ref("");
const pdfStatus = ref<PdfStatus | null>(null);
const view = ref<"html" | "pdf">("html");
const mode = ref<ReaderMode>("bilingual");
const { settings: appearance, setFontSize } = useAppearance();
const fontSize = computed({
  get: () => appearance.value.readingFontSize,
  set: (value: number) => setFontSize("readingFontSize", value),
});
const outlineOpen = ref(window.innerWidth >= 1500);
const annotationsOpen = ref(true);
const languageFilter = ref<Language | "all">("all");
const colorFilter = ref<AnnotationColor | "all">("all");
const blockFilter = ref("");
const selectedId = ref("");
const currentPage = ref(1);
const progress = ref(0);
const imageDialog = ref<{ src: string; alt: string } | null>(null);
const deleteId = ref("");
const saving = ref(false);
interface Draft { annotation: Annotation; revision?: string; rebinding?: boolean }
const draft = ref<Draft | null>(null);
const colors: { value: AnnotationColor; name: string }[] = [{ value: "yellow", name: "黄色" }, { value: "green", name: "绿色" }, { value: "blue", name: "蓝色" }, { value: "pink", name: "粉色" }];
const languages: Language[] = ["zh-CN", "en"];
interface HighlightRect { left: number; top: number; width: number; height: number; color: AnnotationColor; block: boolean; id: string }
const rectangles = ref<HighlightRect[]>([]);
let generation = 0;
let observer: ResizeObserver | undefined;
let redrawFrame = 0;
let saveTimer = 0;
let scrollTimer = 0;
let unmounted = false;
const translations = computed<Record<string, string>>(() => Object.fromEntries(bundle.value?.translations.map((item) => [item.id, item.target]) ?? []));
const media = computed<Record<string, string>>(() => Object.fromEntries(bundle.value?.media.map((item) => [item.asset, item.path]) ?? []));
const mediaHashes = computed<Record<string, string>>(() => Object.fromEntries(bundle.value?.media.map((item) => [item.asset, item.sha256]) ?? []));
const blocks = computed(() => bundle.value ? bodyBlocks(bundle.value) : []);
const toc = computed(() => blocks.value.filter((block) => block.kind === "heading"));
const title = computed(() => translations.value["meta.title"] || bundle.value?.document.metadata.title || "论文");
const resolved = computed(() => records.value.map((record) => ({ ...record, resolutions: bundle.value ? resolveAnnotation(record.annotation, bundle.value.document.source, bundle.value.bundle_revision, regions.value) : [] })));
type ResolvedRecord = (typeof resolved.value)[number];
const visibleRecords = computed(() => resolved.value.filter((record) =>
  (languageFilter.value === "all" || record.annotation.targets.some((target) => target.language === languageFilter.value)) &&
  (colorFilter.value === "all" || record.annotation.color === colorFilter.value) &&
  (!blockFilter.value || record.resolutions.some((item) => item.target.block_id === blockFilter.value))
).sort((a, b) => a.annotation.created_at.localeCompare(b.annotation.created_at)));
const orphanCount = computed(() => resolved.value.filter(isOrphaned).length);
const positionKey = computed(() => {
  const source = bundle.value?.document.source;
  return source ? `knowledge-reading:${source.library_prefix}:${source.item_key}:${source.attachment_key}` : "";
});
const draftKey = computed(() => `knowledge-annotation-draft:${loadedPaperId.value}`);

function isOrphaned(record: ResolvedRecord): boolean { return record.resolutions.some((item) => item.status === "orphaned"); }
function visible(language: Language): boolean { return mode.value === "bilingual" || mode.value === language; }
function annotationCount(blockId: string): number { return resolved.value.filter((record) => record.resolutions.some((item) => item.target.block_id === blockId)).length; }
function errorText(reason: unknown): string { return reason instanceof Error ? reason.message : String(reason); }
function sourceIdentity() {
  const source = bundle.value!.document.source;
  return { library_prefix: source.library_prefix, item_key: source.item_key, attachment_key: source.attachment_key, sha256: source.sha256 };
}

async function refreshAnnotations(): Promise<void> {
  const id = props.paperId;
  const next = await request<AnnotationRecord[]>(`/api/annotations?paper_id=${encodeURIComponent(id)}`);
  if (props.paperId === id) records.value = next;
}

async function load(): Promise<void> {
  const current = ++generation;
  observer?.disconnect();
  loading.value = true;
  loadError.value = "";
  panelError.value = "";
  message.value = "";
  bundle.value = null;
  records.value = [];
  regions.value = [];
  draft.value = null;
  pdfStatus.value = null;
  rectangles.value = [];
  blockFilter.value = "";
  selectedId.value = "";
  const id = props.paperId;
  loadedPaperId.value = id;
  const results = await Promise.allSettled([
    request<PaperBundle>(`/api/papers/${encodeURIComponent(id)}`),
    request<AnnotationRecord[]>(`/api/annotations?paper_id=${encodeURIComponent(id)}`),
    request<PdfStatus>(`/api/papers/${encodeURIComponent(id)}/pdf-status`),
  ]);
  if (current !== generation || unmounted) return;
  const [paperResult, annotationResult, pdfResult] = results;
  if (paperResult.status === "rejected") { loadError.value = errorText(paperResult.reason); loading.value = false; return; }
  bundle.value = paperResult.value;
  if (annotationResult.status === "fulfilled") records.value = annotationResult.value;
  else panelError.value = `批注加载失败：${errorText(annotationResult.reason)}`;
  pdfStatus.value = pdfResult.status === "fulfilled" ? pdfResult.value : { available: false, reason: errorText(pdfResult.reason) };
  mode.value = ["en", "zh-CN", "bilingual"].includes(props.initialLanguage ?? "") ? props.initialLanguage as ReaderMode : "bilingual";
  view.value = "html";
  let saved: { mode?: ReaderMode; block?: string; offset?: number; view?: "html" | "pdf" } = {};
  try {
    saved = JSON.parse(localStorage.getItem(positionKey.value) || "{}");
    if (!props.initialLanguage && ["en", "zh-CN", "bilingual"].includes(saved.mode ?? "")) mode.value = saved.mode!;
    if (saved.view === "pdf" && !props.annotationId && !location.hash) view.value = "pdf";
    const restored = JSON.parse(localStorage.getItem(draftKey.value) || "null") as Draft | null;
    if (restored?.annotation?.schema_version === 1 && Array.isArray(restored.annotation.targets)) { draft.value = restored; message.value = "已恢复尚未保存的批注草稿。"; }
  } catch { /* 无法读取浏览器存储时使用当前阅读设置。 */ }
  loading.value = false;
  await nextTick();
  syncRegions();
  if (typeof ResizeObserver !== "undefined" && canvas.value) { observer = new ResizeObserver(scheduleHighlights); observer.observe(canvas.value); }
  if (props.annotationId) await showAnnotation(props.annotationId);
  else if (location.hash) await goToAnchor(decodeURIComponent(location.hash.slice(1)));
  else if (saved.block && view.value === "html") {
    await goToBlock(saved.block, false);
    scroller.value?.scrollBy({ top: saved.offset || 0 });
  }
  onScroll();
}

function syncRegions(): void {
  if (article.value) regions.value = collectRegions(article.value);
  scheduleHighlights();
}

function scheduleHighlights(): void {
  cancelAnimationFrame(redrawFrame);
  redrawFrame = requestAnimationFrame(drawHighlights);
}

function drawHighlights(): void {
  if (!canvas.value || view.value !== "html") { rectangles.value = []; return; }
  const base = canvas.value.getBoundingClientRect();
  const next: HighlightRect[] = [];
  const draw = (resolution: TargetResolution, color: AnnotationColor, id: string): void => {
    if (resolution.status === "orphaned" || !regionVisible(resolution.region.element)) return;
    const whole = resolution.target.kind === "block";
    const element = resolution.region.element.closest<HTMLElement>("[data-paper-block]") || resolution.region.element;
    const range = rangeForTarget(resolution.region, resolution.target);
    const rects = whole ? [element.getBoundingClientRect()] : range && typeof range.getClientRects === "function" ? [...range.getClientRects()] : [];
    for (const rect of rects) if (rect.width > 0 && rect.height > 0) next.push({ left: rect.left - base.left, top: rect.top - base.top, width: rect.width, height: rect.height, color, block: whole, id });
  };
  for (const record of resolved.value) for (const resolution of record.resolutions) draw(resolution, record.annotation.color, record.annotation.id);
  if (draft.value && bundle.value && !draft.value.rebinding) {
    for (const resolution of resolveAnnotation(draft.value.annotation, bundle.value.document.source, bundle.value.bundle_revision, regions.value)) draw(resolution, draft.value.annotation.color, "draft");
  }
  rectangles.value = next;
}

function openAnnotations(): void {
  annotationsOpen.value = true;
  if ((readerRoot.value?.clientWidth ?? window.innerWidth) < 1050) outlineOpen.value = false;
}

function captureSelection(): void {
  const selection = window.getSelection();
  if (!article.value || !selection?.rangeCount || selection.isCollapsed || saving.value) return;
  if (draft.value?.revision && !draft.value.rebinding) return;
  try {
    const targets = targetsFromRange(article.value, selection.getRangeAt(0));
    if (targets.length) setTargets(targets);
  } catch (reason) { message.value = errorText(reason); }
}

function setTargets(targets: AnnotationTarget[]): void {
  if (!bundle.value || !targets.length) return;
  const now = new Date().toISOString();
  if (draft.value?.rebinding) {
    draft.value = { ...draft.value, rebinding: false, annotation: { ...draft.value.annotation, targets, paper_id: bundle.value.paper_id, source: sourceIdentity(), bundle_revision: bundle.value.bundle_revision } };
    message.value = "已选定新位置，保存后更新批注。";
  } else {
    const previous = draft.value?.revision ? null : draft.value;
    draft.value = {
      annotation: {
        schema_version: 1, id: previous?.annotation.id || uuid(), paper_id: bundle.value.paper_id,
        bundle_revision: bundle.value.bundle_revision, source: sourceIdentity(),
        targets, body: previous?.annotation.body || "", color: previous?.annotation.color || "yellow", created_at: previous?.annotation.created_at || now, updated_at: now,
      },
    };
    message.value = targets.length > 1 ? `已选择 ${targets.length} 个段落，保存为一条批注。` : "已选择文字，可以添加评论或直接保存高亮。";
  }
  panelError.value = "";
  openAnnotations();
  scheduleHighlights();
}

function annotateBlock(blockId: string, field: TargetField, language: Language): void {
  if (saving.value || (draft.value?.revision && !draft.value.rebinding)) return;
  const region = regions.value.find((candidate) => candidate.blockId === blockId && candidate.field === field && candidate.language === language);
  if (!region?.text) { message.value = "这个块没有可保存的内容。"; return; }
  setTargets([makeTarget(region, 0, [...region.text].length, "block")]);
}

function editAnnotation(record: AnnotationRecord): void {
  draft.value = { annotation: JSON.parse(JSON.stringify(record.annotation)) as Annotation, revision: record.revision };
  panelError.value = "";
  selectedId.value = record.annotation.id;
  openAnnotations();
}

function rebindAnnotation(record: AnnotationRecord): void {
  editAnnotation(record);
  draft.value!.rebinding = true;
  view.value = "html";
  message.value = "请在正文重新选择文字，或点击图表、公式的“整块批注”，再保存。";
}

async function saveAnnotation(): Promise<void> {
  if (!draft.value || saving.value || draft.value.rebinding) return;
  saving.value = true;
  panelError.value = "";
  const current = draft.value;
  const annotation = { ...current.annotation, updated_at: new Date().toISOString() };
  try {
    const result = await request<AnnotationRecord>(current.revision ? `/api/annotations/${annotation.id}` : "/api/annotations", {
      method: current.revision ? "PUT" : "POST", body: JSON.stringify(annotation),
      headers: current.revision ? { "If-Match": `"${current.revision}"` } : undefined,
    });
    records.value = [...records.value.filter((record) => record.annotation.id !== result.annotation.id), result];
    selectedId.value = result.annotation.id;
    draft.value = null;
    window.getSelection()?.removeAllRanges();
    message.value = "批注已保存。";
  } catch (reason) {
    panelError.value = reason instanceof ApiError && reason.status === 412 ? "保存冲突：文件已被其他页面或程序修改。草稿已保留，请查看最新批注后重新编辑。" : `${errorText(reason)}；批注草稿已保留。`;
    if (reason instanceof ApiError && reason.status === 412) await refreshAnnotations().catch(() => undefined);
  } finally { saving.value = false; }
}

function cancelDraft(): void { draft.value = null; message.value = ""; panelError.value = ""; window.getSelection()?.removeAllRanges(); }

async function deleteAnnotation(record: AnnotationRecord): Promise<void> {
  saving.value = true;
  panelError.value = "";
  try {
    await request<void>(`/api/annotations/${record.annotation.id}`, { method: "DELETE", headers: { "If-Match": `"${record.revision}"` } });
    records.value = records.value.filter((item) => item.annotation.id !== record.annotation.id);
    if (draft.value?.annotation.id === record.annotation.id) draft.value = null;
    deleteId.value = "";
    message.value = "批注已删除。";
  } catch (reason) { panelError.value = errorText(reason); if (reason instanceof ApiError && reason.status === 412) await refreshAnnotations().catch(() => undefined); }
  finally { saving.value = false; }
}

async function goToBlock(id: string, smooth = true): Promise<void> {
  view.value = "html";
  await nextTick();
  const element = article.value?.querySelector<HTMLElement>(`[data-paper-block="${CSS.escape(id)}"]`) || article.value?.querySelector<HTMLElement>(`[id="${CSS.escape(id)}"]`);
  if (element && scroller.value) scroller.value.scrollTo({ top: scroller.value.scrollTop + element.getBoundingClientRect().top - scroller.value.getBoundingClientRect().top - 24, behavior: smooth ? "smooth" : "instant" });
}

async function goToAnchor(anchor: string): Promise<void> {
  const id = anchor === "abstract" ? "meta.abstract" : anchor.startsWith("block-") ? anchor.slice(6) : anchor;
  await goToBlock(id, false);
}

async function showAnnotation(id: string): Promise<void> {
  const record = resolved.value.find((item) => item.annotation.id === id);
  if (!record) { message.value = "当前论文中未找到这条批注。"; return; }
  selectedId.value = id;
  languageFilter.value = "all";
  colorFilter.value = "all";
  blockFilter.value = "";
  openAnnotations();
  const first = record.resolutions.find((item) => item.status !== "orphaned");
  if (!first) { message.value = "此批注需要重新定位，原摘录已保留。"; return; }
  if (!visible(first.target.language)) mode.value = first.target.language;
  await goToBlock(first.target.block_id);
  await nextTick();
  readerRoot.value?.querySelector(`[data-annotation-id="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest" });
}

function showBlockAnnotations(id: string): void { blockFilter.value = id; languageFilter.value = "all"; colorFilter.value = "all"; openAnnotations(); }

function insertNote(record: ResolvedRecord): void {
  if (!bundle.value || isOrphaned(record)) return;
  emit("insertNote", annotationMarkdown({ ...record.annotation, targets: record.resolutions.map((item) => item.target) }, bundle.value), bundle.value.paper_id);
}

function onArticleClick(event: MouseEvent): void {
  const link = (event.target as Element | null)?.closest<HTMLAnchorElement>("a[href]");
  if (!link) return;
  const href = link.getAttribute("href") || "";
  if (href.startsWith("#")) { event.preventDefault(); void goToAnchor(decodeURIComponent(href.slice(1))); }
  else if (/^https?:\/\//i.test(href)) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
  else { event.preventDefault(); emit("navigate", `/papers/${encodeURIComponent(props.paperId)}/${href}`); }
}

function currentPosition(): { block: string; offset: number } {
  if (!scroller.value || !article.value) return { block: "", offset: 0 };
  const top = scroller.value.getBoundingClientRect().top + 24;
  const elements = [...article.value.querySelectorAll<HTMLElement>("[data-paper-block]")];
  const element = elements.find((item) => item.getBoundingClientRect().bottom > top) || elements.at(-1);
  return { block: element?.dataset.paperBlock || "", offset: element ? top - element.getBoundingClientRect().top : 0 };
}

function savePosition(): void {
  if (!bundle.value || loading.value || !positionKey.value) return;
  try { localStorage.setItem(positionKey.value, JSON.stringify({ ...currentPosition(), mode: mode.value, view: view.value })); } catch { /* 存储空间不足不影响阅读。 */ }
}

function onScroll(): void {
  clearTimeout(scrollTimer);
  scrollTimer = window.setTimeout(() => {
    const element = scroller.value;
    if (!element) return;
    progress.value = element.scrollHeight > element.clientHeight ? Math.round(100 * element.scrollTop / (element.scrollHeight - element.clientHeight)) : 0;
    const position = currentPosition();
    currentPage.value = (blocks.value.find((block) => block.id === position.block)?.page ?? 0) + 1;
    savePosition();
  }, 180);
}

function saveDraft(): void {
  if (loading.value) return;
  try { if (draft.value) localStorage.setItem(draftKey.value, JSON.stringify(draft.value)); else localStorage.removeItem(draftKey.value); } catch { panelError.value = "浏览器无法保存草稿，请保持页面打开并完成保存。"; }
}

function toggleOutline(): void { outlineOpen.value = !outlineOpen.value; if (outlineOpen.value && (readerRoot.value?.clientWidth ?? 1200) < 1050) annotationsOpen.value = false; }
function onHashChange(): void { if (bundle.value && location.hash) void goToAnchor(decodeURIComponent(location.hash.slice(1))); }
watch(() => props.paperId, () => { savePosition(); saveDraft(); void load(); }, { immediate: true });
watch(() => props.annotationId, (id) => { if (id && bundle.value) void showAnnotation(id); });
watch(() => props.initialLanguage, (language) => { if (language && ["en", "zh-CN", "bilingual"].includes(language)) mode.value = language as ReaderMode; });
watch([mode, view, fontSize], async () => { await nextTick(); syncRegions(); if (canvas.value) observer?.observe(canvas.value); savePosition(); });
watch([records, draft], () => { scheduleHighlights(); clearTimeout(saveTimer); saveTimer = window.setTimeout(saveDraft, 120); }, { deep: true });
watch([annotationsOpen, outlineOpen], async () => { await nextTick(); scheduleHighlights(); });
onMounted(() => window.addEventListener("hashchange", onHashChange));
onBeforeUnmount(() => { savePosition(); saveDraft(); unmounted = true; generation++; observer?.disconnect(); cancelAnimationFrame(redrawFrame); clearTimeout(saveTimer); clearTimeout(scrollTimer); window.removeEventListener("hashchange", onHashChange); });
</script>

<template>
  <section ref="readerRoot" class="paper-reader">
    <div v-if="loading" class="reader-state" role="status"><span class="loading-mark">书</span><p>正在打开论文…</p></div>
    <div v-else-if="loadError" class="reader-state" role="alert"><h2>论文暂时无法打开</h2><p>{{ loadError }}</p><button type="button" @click="load">重新加载</button></div>
    <template v-else-if="bundle">
      <header class="reader-toolbar">
        <div class="toolbar-left"><button type="button" class="quiet-button" :aria-pressed="outlineOpen" @click="toggleOutline">☷ 目录</button><span class="reading-progress">{{ view === 'html' ? `原文第 ${currentPage} 页 · ${progress}%` : '原 PDF' }}</span></div>
        <div class="reader-modes" aria-label="阅读语言"><button v-for="item in [{ value: 'zh-CN', label: '中文' }, { value: 'en', label: '英文' }, { value: 'bilingual', label: '双语' }]" :key="item.value" type="button" :aria-pressed="view === 'html' && mode === item.value" @click="mode = item.value as ReaderMode; view = 'html'">{{ item.label }}</button><button type="button" :aria-pressed="view === 'pdf'" @click="view = 'pdf'">原 PDF</button></div>
        <div class="toolbar-right"><button type="button" class="quiet-button size-button" aria-label="减小字号" :disabled="fontSize <= 12 || view !== 'html'" @click="fontSize--">A−</button><button type="button" class="quiet-button size-button" aria-label="增大字号" :disabled="fontSize >= 28 || view !== 'html'" @click="fontSize++">A+</button><button type="button" class="quiet-button" :aria-pressed="annotationsOpen" @click="annotationsOpen ? annotationsOpen = false : openAnnotations()">批注 <span class="count-pill">{{ records.length }}</span></button></div>
      </header>
      <div class="paper-layout">
        <aside v-if="outlineOpen && view === 'html'" class="paper-outline" aria-label="论文目录"><div class="aside-title">本篇目录</div><button type="button" @click="goToBlock('meta.title')">论文信息</button><button v-if="bundle.document.metadata.abstract" type="button" @click="goToBlock('meta.abstract')">摘要</button><button v-for="block in toc" :key="block.id" type="button" :class="{ 'outline-child': block.level > 2 }" @click="goToBlock(block.id)">{{ mode === 'en' ? block.source : translations[block.segment_id] || block.source }}</button></aside>
        <div class="paper-content">
          <div v-if="view === 'pdf'" class="pdf-pane"><PdfViewer v-if="pdfStatus?.available" :paper-id="paperId" :source-hash="bundle.document.source.sha256" /><div v-else class="reader-state"><h2>原 PDF 暂不可用</h2><p>{{ pdfStatus?.reason || '未找到与论文来源哈希一致的 PDF 文件。' }}</p><button type="button" @click="view = 'html'">继续阅读正文</button></div></div>
          <div v-show="view === 'html'" ref="scroller" class="paper-scroll" @scroll.passive="onScroll">
            <div ref="canvas" class="paper-canvas" :style="{ '--reading-font-size': `${fontSize}px` }">
              <article ref="article" class="paper-article" :class="`mode-${mode}`" @pointerup="captureSelection" @keyup.shift="captureSelection" @click="onArticleClick" @load.capture="scheduleHighlights">
                <header id="meta.title" class="paper-hero" data-paper-block="meta.title"><p class="paper-eyebrow" data-anchor-ignore>论文阅读 <span>·</span> {{ bundle.document.metadata.date || '未标日期' }}</p><h1><AnchoredText block-id="meta.title" field="meta.title" language="zh-CN" :visible="visible('zh-CN') && !!translations['meta.title']" :html="renderRich(translations['meta.title'] || '')" /><AnchoredText block-id="meta.title" field="meta.title" language="en" :visible="visible('en') || !translations['meta.title']" :html="renderRich(bundle.document.metadata.title)" /></h1><p class="paper-authors">{{ [...new Set(bundle.document.metadata.creators)].join(' · ') }}</p><div class="paper-meta"><span v-if="bundle.document.metadata.publication">{{ bundle.document.metadata.publication }}</span><a v-if="bundle.document.metadata.doi" :href="`https://doi.org/${bundle.document.metadata.doi}`">DOI {{ bundle.document.metadata.doi }} ↗</a></div></header>
                <div v-for="note in bundle.document.front_matter_notes" :id="blockAnchor(note.id)" :key="note.id" :data-paper-block="note.id" class="paper-note"><sup data-anchor-ignore>{{ note.marker }}</sup><AnchoredText v-for="language in languages" :key="language" :block-id="note.id" field="note" :language="language" :visible="visible(language)" :html="renderRich(language === 'en' ? note.source : translations[note.segment_id] || '')" /></div>
                <section v-if="bundle.document.metadata.abstract" id="meta.abstract" data-paper-block="meta.abstract" class="paper-abstract"><h2 data-anchor-ignore>摘要 <span>元数据摘要</span></h2><AnchoredText v-for="language in languages" :key="language" block-id="meta.abstract" field="meta.abstract" :language="language" :visible="visible(language)" :html="renderRich(language === 'en' ? bundle.document.metadata.abstract : translations['meta.abstract'] || '')" /><button v-if="annotationCount('meta.abstract')" type="button" class="meta-annotation-count" data-anchor-ignore @click="showBlockAnnotations('meta.abstract')">{{ annotationCount('meta.abstract') }} 条批注</button></section>
                <PaperBlock v-for="block in blocks" :key="block.id" :block="block" :mode="mode" :paper-id="paperId" :translations="translations" :media="media" :media-hashes="mediaHashes" :annotation-count="annotationCount(block.id)" @open-image="(src, alt) => imageDialog = { src, alt }" @annotate="annotateBlock" @show-annotations="showBlockAnnotations" />
                <section v-if="bundle.document.endnotes.length" class="paper-endnotes"><h2>注释</h2><div v-for="note in bundle.document.endnotes" :id="blockAnchor(note.id)" :key="note.id" :data-paper-block="note.id" class="paper-note"><sup data-anchor-ignore>{{ note.marker }}</sup><AnchoredText v-for="language in languages" :key="language" :block-id="note.id" field="note" :language="language" :visible="visible(language)" :html="renderRich(language === 'en' ? note.url || note.source : translations[note.segment_id] || note.url || '')" /><span class="note-page" data-anchor-ignore>原文第 {{ note.page + 1 }} 页</span></div></section>
                <footer class="paper-end" data-anchor-ignore><span>全文完</span><button type="button" @click="goToBlock('meta.title')">返回开头 ↑</button></footer>
              </article>
              <div class="highlight-layer" aria-hidden="true"><span v-for="(rect, index) in rectangles" :key="`${rect.id}-${index}`" :class="[`highlight-${rect.color}`, { 'block-highlight': rect.block, 'selected-highlight': rect.id === selectedId }]" :style="{ left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px` }" /></div>
            </div>
          </div>
        </div>
        <aside v-if="annotationsOpen" class="annotation-sidebar" aria-label="论文批注">
          <header class="annotation-header"><h2>批注 <span>{{ records.length }}</span></h2><button type="button" class="quiet-button" aria-label="收起批注" @click="annotationsOpen = false">×</button></header>
          <div class="annotation-filters"><select v-model="languageFilter" aria-label="按批注语言筛选"><option value="all">全部语言</option><option value="zh-CN">中文</option><option value="en">英文</option></select><select v-model="colorFilter" aria-label="按批注颜色筛选"><option value="all">全部颜色</option><option v-for="color in colors" :key="color.value" :value="color.value">{{ color.name }}</option></select></div>
          <button v-if="blockFilter" type="button" class="filter-chip" @click="blockFilter = ''">当前段落 ×</button>
          <p v-if="orphanCount" class="orphan-summary">{{ orphanCount }} 条批注需要重新定位</p>
          <p v-if="message" class="panel-message" role="status">{{ message }}</p>
          <div v-if="panelError" class="panel-error" role="alert">{{ panelError }}<button type="button" @click="refreshAnnotations().then(() => panelError = '').catch(reason => panelError = errorText(reason))">重新读取批注</button></div>
          <form v-if="draft" class="annotation-draft" @submit.prevent="saveAnnotation"><div class="draft-title">{{ draft.revision ? (draft.rebinding ? '重新定位批注' : '编辑批注') : '新批注' }}<span>{{ draft.annotation.targets[0]?.language === 'zh-CN' ? '中文' : '英文' }}</span></div><blockquote>{{ draft.annotation.targets.map(target => target.exact).join(' … ') }}</blockquote><label class="comment-label" for="annotation-comment">评论</label><textarea id="annotation-comment" v-model="draft.annotation.body" placeholder="记录你的想法，也可以只保存高亮…" rows="4" :disabled="saving" /><fieldset class="color-picker"><legend>高亮颜色</legend><label v-for="color in colors" :key="color.value" :class="[`color-${color.value}`, { chosen: draft.annotation.color === color.value }]" :title="color.name"><input v-model="draft.annotation.color" type="radio" name="annotation-color" :value="color.value" :aria-label="color.name"><span /></label></fieldset><div class="draft-actions"><button type="button" class="quiet-button" :disabled="saving" @click="cancelDraft">取消</button><button type="submit" class="primary-button" :disabled="saving || draft.rebinding">{{ saving ? '正在保存…' : '保存批注' }}</button></div><p class="draft-hint">草稿保存在当前浏览器</p></form>
          <div class="annotation-list"><div v-if="!records.length && !draft" class="annotation-empty"><span>✎</span><h3>留下阅读的痕迹</h3><p>选择正文中的文字，保存高亮或写下评论。</p><p>图表与公式可以添加整块批注。</p></div><p v-else-if="!visibleRecords.length" class="empty-filter">没有符合筛选条件的批注</p><article v-for="record in visibleRecords" :key="record.annotation.id" :data-annotation-id="record.annotation.id" class="annotation-card" :class="[`card-${record.annotation.color}`, { selected: selectedId === record.annotation.id, orphaned: isOrphaned(record) }]"><div class="annotation-card-meta"><span>{{ record.annotation.targets[0]?.language === 'zh-CN' ? '中文' : '英文' }} · {{ new Date(record.annotation.created_at).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' }) }}</span><span v-if="isOrphaned(record)" class="orphan-label">需要重新定位</span><span v-else-if="record.resolutions.some(item => item.status === 'relocated')" class="relocated-label">已匹配新版本</span></div><button type="button" class="quote-button" @click="showAnnotation(record.annotation.id)"><blockquote>{{ record.annotation.targets.map(target => target.exact).join(' … ') }}</blockquote></button><p v-if="record.annotation.body" class="annotation-body">{{ record.annotation.body }}</p><p v-if="isOrphaned(record)" class="orphan-reason">{{ record.resolutions.find(item => item.status === 'orphaned')?.reason }}</p><div class="annotation-actions"><button type="button" :disabled="isOrphaned(record)" :title="isOrphaned(record) ? '重新定位后可加入笔记' : '将摘录、评论和来源加入笔记'" @click="insertNote(record)">加入笔记 ↗</button><button type="button" @click="editAnnotation(record)">编辑</button><button v-if="isOrphaned(record)" type="button" @click="rebindAnnotation(record)">重新绑定</button><button type="button" @click="deleteId = record.annotation.id">删除</button></div><div v-if="deleteId === record.annotation.id" class="delete-confirm"><span>删除这条批注？</span><button type="button" :disabled="saving" @click="deleteAnnotation(record)">确认删除</button><button type="button" @click="deleteId = ''">取消</button></div></article></div>
        </aside>
      </div>
      <div v-if="imageDialog" class="paper-image-dialog" role="dialog" aria-modal="true" aria-label="查看论文图片" @click.self="imageDialog = null" @keydown.esc="imageDialog = null"><button type="button" autofocus aria-label="关闭图片" @click="imageDialog = null">×</button><img :src="imageDialog.src" :alt="imageDialog.alt"></div>
    </template>
  </section>
</template>

<style scoped>
.paper-reader { display: flex; flex-direction: column; min-width: 0; min-height: 0; height: 100%; overflow: hidden; background: var(--surface-alt); color: var(--ink); font-family: Inter, "Noto Sans SC", "Microsoft YaHei", sans-serif; --highlight-blend: multiply; --annotation-yellow-ink: #8b805b; --annotation-green-ink: #758468; --annotation-blue-ink: #708394; --annotation-pink-ink: #997b83; }
:global([data-color-scheme="dark"] .paper-reader) { --highlight-blend: screen; --annotation-yellow-ink: #e4cf83; --annotation-green-ink: #b3d5a6; --annotation-blue-ink: #b0d1e9; --annotation-pink-ink: #e4b8c4; }
.paper-reader button, .paper-reader input, .paper-reader select, .paper-reader textarea { font: inherit; }
.paper-reader button { cursor: pointer; }
.paper-reader button:disabled { cursor: default; opacity: .45; }
.paper-reader button:focus-visible, .paper-reader select:focus-visible, .paper-reader textarea:focus-visible { outline: 2px solid var(--focus); outline-offset: 3px; }
.reader-toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: .5rem; min-height: 64px; padding: .7rem 1.2rem; border-bottom: 1px solid var(--line); background: var(--surface); font-size: 12px; flex-shrink: 0; }
.toolbar-left, .toolbar-right { display: flex; align-items: center; gap: .55rem; }
.reading-progress { color: var(--muted); white-space: nowrap; }
.reader-modes { display: flex; padding: 3px; background: var(--soft); border-radius: 7px; }
.reader-modes button { border: none; color: var(--muted); background: transparent; padding: 7px 11px; border-radius: 5px; }
.reader-modes button[aria-pressed="true"] { background: var(--surface); color: var(--accent); box-shadow: 0 1px 4px var(--shadow); }
.quiet-button { border: 0; background: transparent; color: var(--ink); padding: .4rem; border-radius: 4px; }
.quiet-button:hover { background: var(--hover); }
.count-pill { border-radius: 12px; padding: 1px 5px; background: var(--selected); color: var(--accent); margin-left: 3px; }
.paper-layout { display: flex; flex: 1; min-height: 0; }
.paper-content { flex: 1; min-width: 0; min-height: 0; }
.paper-scroll { height: 100%; overflow-y: auto; overflow-x: hidden; scroll-behavior: auto; }
.paper-canvas { position: relative; width: min(100%, 920px); margin: 0 auto; min-height: 100%; background: var(--surface); box-shadow: 0 0 22px var(--shadow); }
.paper-article { position: relative; padding: 50px clamp(24px, 5vw, 68px) 32px; font-size: var(--reading-font-size, 17px); line-height: 1.9; overflow-wrap: anywhere; }
.paper-outline { width: 180px; flex: 0 0 180px; padding: 28px 14px 30px 20px; overflow-y: auto; border-right: 1px solid var(--line); background: var(--sidebar); font-size: 12px; }
.aside-title { font-weight: 600; color: var(--muted); letter-spacing: .08em; margin: 0 0 18px 7px; font-size: 11px; }
.paper-outline button { display: block; width: 100%; background: none; border: 0; text-align: left; padding: 8px 7px; line-height: 1.65; color: var(--muted); border-radius: 5px; }
.paper-outline button:hover { background: var(--hover); color: var(--accent); }
.paper-outline .outline-child { padding-left: 18px; font-size: 11px; color: var(--faint); }
.paper-eyebrow { color: var(--muted); text-transform: uppercase; font: 11px/1.5 sans-serif; letter-spacing: .12em; margin: 0 0 21px; }
.paper-eyebrow span { padding: 0 6px; }
.paper-hero h1 { margin: 0; color: var(--ink); font-family: Georgia, "Noto Serif SC", "Songti SC", SimSun, serif; font-size: 1.7em; line-height: 1.55; font-weight: 600; }
.paper-hero h1 :deep(p) { margin: 0 0 .5em; }
.mode-bilingual .paper-hero h1 :deep(.text-en) { font-size: .64em; font-weight: 400; color: var(--muted); line-height: 1.65; }
.paper-authors { color: var(--muted); font-size: 12px; line-height: 1.9; margin: 22px 0 9px; }
.paper-meta { display: flex; gap: 4px 16px; flex-wrap: wrap; color: var(--faint); font-size: 11px; padding-bottom: 30px; border-bottom: 1px solid var(--line); }
.paper-meta a { color: var(--accent); text-decoration: none; }
.paper-abstract { margin: 30px 0 38px; padding: 0 0 20px; border-bottom: 1px solid var(--line); }
.paper-abstract > h2 { font-size: .88em; margin: 0 0 16px; font-weight: 600; color: var(--ink); }
.paper-abstract > h2 span { font: 10px/1.4 sans-serif; color: var(--faint); letter-spacing: .04em; margin-left: 10px; }
.paper-article :deep(.text-en) { font-family: Georgia, "Times New Roman", serif; }
.paper-article :deep(.text-zh) { font-family: "Noto Serif SC", "Songti SC", SimSun, serif; }
.paper-article :deep(.anchor-text p) { margin: 0 0 .8em; }
.mode-bilingual :deep(.text-en) { color: var(--muted); font-size: .88em; line-height: 1.8; }
.paper-article :deep(.paper-block) { position: relative; margin: 0 0 25px; }
.paper-article :deep(.heading-pair) { padding-top: 20px; margin: 0 0 20px; }
.paper-article :deep(.heading-pair h2), .paper-article :deep(.heading-pair h3), .paper-article :deep(.heading-pair h4), .paper-article :deep(.heading-pair h5), .paper-article :deep(.heading-pair h6) { color: var(--ink); font-weight: 600; font-size: 1.22em; line-height: 1.7; margin: 0; }
.paper-article :deep(.heading-pair h3) { font-size: 1.1em; }
.paper-article :deep(.heading-pair h4), .paper-article :deep(.heading-pair h5), .paper-article :deep(.heading-pair h6) { font-size: 1em; }
.paper-article :deep(.heading-pair .anchor-text p) { margin: 0; }
.paper-article :deep(.heading-pair .text-en) { font-family: Georgia, serif; font-size: .8em; font-weight: 400; }
.mode-en :deep(.heading-pair .text-en) { font-size: 1em; font-weight: 600; }
.paper-article :deep(.block-tools) { display: flex; justify-content: flex-end; align-items: center; gap: .65rem; font: 10px/1.6 sans-serif; margin-top: 5px; user-select: none; }
.paper-article :deep(.block-tools button), .meta-annotation-count { border: none; border-radius: 3px; background: var(--soft); color: var(--muted); padding: 3px 6px; cursor: pointer; font-size: 10px; }
.paper-article :deep(.page-marker) { color: var(--faint); }
.paper-article :deep(.block-tools .annotation-count), .meta-annotation-count { background: var(--warning-bg); color: var(--warning); }
.paper-article :deep(.figure-members) { display: flex; flex-wrap: wrap; justify-content: center; gap: 14px; }
.paper-article :deep(.figure-members.layout-column) { flex-direction: column; align-items: center; }
.paper-article :deep(.figure-member) { flex: 1 1 180px; max-width: 100%; text-align: center; font: 12px/1.8 Georgia, serif; }
.paper-article :deep(.figure-open) { border: 1px solid var(--line); background: var(--surface); padding: 5px; max-width: 100%; cursor: zoom-in; }
.paper-article :deep(.figure-open img) { display: block; width: auto; max-width: 100%; max-height: 680px; object-fit: contain; margin: 0 auto; }
.paper-article :deep(.figure-identity) { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
.paper-article :deep(.block-caption) { margin: 12px 0; font-size: .88em; line-height: 1.8; }
.paper-article :deep(.block-footnote), .paper-note { font-size: .78em; color: var(--muted); }
.paper-article :deep(.table-scroll), .paper-article :deep(.equation-scroll), .paper-article :deep(.code-scroll) { max-width: 100%; overflow-x: auto; padding: 5px 0; }
.paper-article :deep(table) { width: 100%; border-collapse: collapse; font-size: .82em; margin-bottom: 14px; white-space: normal; }
.paper-article :deep(th), .paper-article :deep(td) { border-bottom: 1px solid var(--line); padding: 7px 10px; text-align: left; min-width: 4em; }
.paper-article :deep(th) { background: var(--soft); color: var(--ink); }
.paper-article :deep(pre) { padding: 14px; background: var(--soft); border-radius: 4px; font-size: .8em; }
.paper-article :deep(.katex-display) { overflow-x: auto; overflow-y: hidden; padding: .25em 0; margin: .7em 0; }
.paper-article :deep(.katex) { color: var(--ink); font-size: 1.08em; }
.paper-article :deep(.translation-missing) { font-size: 12px; color: var(--faint); }
.paper-note { margin: 18px 0; position: relative; }
.paper-note sup { color: var(--muted); }
.note-page { font-size: 10px; color: var(--faint); }
.paper-endnotes > h2 { font-size: 1.1em; }
.paper-end { display: flex; justify-content: space-between; padding: 30px 0 10px; border-top: 1px solid var(--line); color: var(--faint); font-size: 11px; }
.paper-end button { background: none; border: 0; color: var(--accent); }
.highlight-layer { position: absolute; inset: 0; pointer-events: none; overflow: hidden; mix-blend-mode: var(--highlight-blend); }
.highlight-layer span { position: absolute; border-radius: 2px; }
.highlight-yellow { background: #f4dc6260; }
.highlight-green { background: #9cc89160; }
.highlight-blue { background: #8bbce460; }
.highlight-pink { background: #e4a2b260; }
.highlight-layer .block-highlight { background: transparent; border: 2px solid #d1bc5b; border-radius: 5px; }
.highlight-layer .block-highlight.highlight-green { border-color: #87b17b; }.highlight-layer .block-highlight.highlight-blue { border-color: #7faacc; }.highlight-layer .block-highlight.highlight-pink { border-color: #cf90a0; }
.highlight-layer .selected-highlight { box-shadow: 0 1px 0 var(--focus); }
.annotation-sidebar { flex: 0 0 280px; width: 280px; display: flex; flex-direction: column; padding: 0 18px 20px; border-left: 1px solid var(--line); background: var(--surface); overflow-y: auto; font-size: 12px; }
.annotation-header { display: flex; justify-content: space-between; align-items: center; padding: 24px 0 18px; }
.annotation-header h2 { font-size: 13px; font-weight: 600; margin: 0; color: var(--ink); }
.annotation-header h2 span { margin-left: 5px; color: var(--faint); font-weight: 400; }
.annotation-filters { display: flex; gap: 7px; margin: 0 0 16px; }
.annotation-filters select { border: 1px solid var(--line); border-radius: 5px; padding: 6px 5px; font-size: 11px; color: var(--muted); background: var(--surface); min-width: 0; flex: 1; }
.filter-chip { align-self: start; border: 0; border-radius: 4px; background: var(--selected); padding: 5px 8px; font-size: 11px; color: var(--accent); margin-bottom: 8px; }
.annotation-list { padding-top: 2px; }
.annotation-empty { padding: 70px 7px 0; text-align: center; color: var(--muted); line-height: 1.9; font-size: 11px; }
.annotation-empty > span { display: inline-flex; width: 45px; height: 45px; border: 1px solid var(--line); border-radius: 50%; align-items: center; justify-content: center; color: var(--faint); font: 26px Georgia, serif; }
.annotation-empty h3 { margin: 16px 0 12px; font-size: 12px; font-weight: 400; color: var(--muted); }
.annotation-empty p { margin: 5px 0; }.empty-filter { color: var(--muted); line-height: 1.8; }
.panel-message { color: var(--success); font-size: 11px; line-height: 1.8; background: var(--soft); padding: 9px 10px; border-radius: 4px; margin: 0 0 12px; }
.panel-error { font-size: 11px; color: var(--danger); background: var(--danger-bg); line-height: 1.8; padding: 10px; margin-bottom: 14px; border-radius: 4px; }
.panel-error button { display: block; border: none; color: var(--danger); text-decoration: underline; padding: 0; margin-top: 5px; background: transparent; }
.annotation-draft { border: 1px solid var(--line); border-radius: 6px; padding: 13px; margin-bottom: 20px; background: var(--surface); }
.draft-title { display: flex; justify-content: space-between; color: var(--ink); font-size: 12px; }.draft-title span { font-size: 10px; color: var(--muted); }
.annotation-draft blockquote { border-left: 2px solid var(--warning); color: var(--warning); padding-left: 9px; margin: 12px 0; max-height: 105px; overflow: auto; line-height: 1.8; font-size: 11px; overflow-wrap: anywhere; }
.comment-label { display: block; color: var(--muted); font-size: 10px; margin-bottom: 6px; }
.annotation-draft textarea { display: block; width: 100%; box-sizing: border-box; resize: vertical; min-height: 90px; background: var(--surface-alt); border: 1px solid var(--line); border-radius: 4px; padding: 9px; color: var(--ink); line-height: 1.8; font-size: 12px; }
.annotation-draft textarea::placeholder { color: var(--faint); }
.color-picker { display: flex; gap: 8px; margin: 12px 0; padding: 0; border: 0; }.color-picker legend { font-size: 10px; color: var(--muted); margin-bottom: 8px; }.color-picker label { display: grid; place-items: center; position: relative; width: 23px; height: 23px; border: 1px solid transparent; border-radius: 50%; cursor: pointer; }.color-picker label.chosen { border-color: var(--accent); }.color-picker input { position: absolute; opacity: 0; width: 100%; height: 100%; margin: 0; }.color-picker span { width: 15px; height: 15px; border-radius: 50%; }.color-yellow span { background: #e9d47d; }.color-green span { background: #a8c69b; }.color-blue span { background: #9dbdd4; }.color-pink span { background: #dca6b0; }
.draft-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 13px; }.primary-button { background: var(--accent); color: var(--on-accent); border: none; border-radius: 4px; padding: 7px 12px; font-size: 11px; }.draft-hint { margin: 10px 0 0; text-align: right; color: var(--faint); font-size: 9px; }
.annotation-card { position: relative; padding: 13px 0 17px; margin-bottom: 13px; border-bottom: 1px solid var(--line); }.annotation-card.selected { border-radius: 5px; outline: 1px solid var(--focus); outline-offset: 7px; }.annotation-card-meta { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px; color: var(--faint); font-size: 10px; margin-bottom: 11px; }.quote-button { text-align: left; display: block; width: 100%; border: none; padding: 0; background: transparent; }.annotation-card blockquote { margin: 0; padding: 1px 0 1px 10px; border-left: 2px solid #d6c371; color: var(--annotation-yellow-ink); font-family: Georgia, "Noto Serif SC", serif; font-size: 12px; line-height: 1.8; overflow-wrap: anywhere; white-space: pre-wrap; max-height: 170px; overflow-y: auto; }.card-green blockquote { border-color: #a7be91; color: var(--annotation-green-ink); }.card-blue blockquote { border-color: #9ab8ce; color: var(--annotation-blue-ink); }.card-pink blockquote { border-color: #d3a1ac; color: var(--annotation-pink-ink); }
.annotation-body { color: var(--ink); font-size: 12px; line-height: 1.8; white-space: pre-wrap; overflow-wrap: anywhere; margin: 11px 0; }.annotation-actions { display: flex; flex-wrap: wrap; gap: 11px; padding-top: 9px; }.annotation-actions button { padding: 0; background: transparent; border: none; color: var(--muted); font-size: 10px; }.annotation-actions button:first-child { color: var(--accent); }.annotation-actions button:hover { text-decoration: underline; }
.orphan-summary, .orphan-label, .orphan-reason { color: var(--warning); font-size: 10px; line-height: 1.8; }.orphan-summary { margin: 0 0 12px; }.orphan-reason { margin: 9px 0 0; }.relocated-label { color: var(--success); }.delete-confirm { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; font-size: 10px; color: var(--danger); padding: 12px 0 0; }.delete-confirm button { border: 0; padding: 3px 5px; background: var(--danger-bg); color: var(--danger); }
.reader-state { display: flex; flex: 1; flex-direction: column; justify-content: center; align-items: center; padding: 2rem; text-align: center; line-height: 1.9; color: var(--muted); }.reader-state h2 { color: var(--ink); font-size: 18px; }.reader-state button { border: 1px solid var(--line); border-radius: 5px; background: var(--surface); padding: 9px 15px; color: var(--accent); }.loading-mark { display: grid; place-items: center; width: 50px; height: 60px; border: 1px solid var(--line); border-radius: 3px 7px 7px 3px; font-family: SimSun, serif; color: var(--muted); }.pdf-pane { height: 100%; display: flex; flex-direction: column; min-height: 0; }
.paper-image-dialog { position: fixed; inset: 0; z-index: 100; background: var(--overlay); display: flex; align-items: center; justify-content: center; padding: 45px; }.paper-image-dialog img { max-width: 100%; max-height: 100%; object-fit: contain; }.paper-image-dialog button { position: absolute; right: 22px; top: 15px; border: none; background: var(--surface); color: var(--ink); border-radius: 5px; font-size: 30px; }
@media (max-width: 1150px) { .reader-toolbar { padding: .65rem .8rem; }.reading-progress { display: none; }.annotation-sidebar { width: 250px; flex-basis: 250px; padding-left: 14px; padding-right: 14px; }.paper-article { padding-left: 28px; padding-right: 28px; }.size-button { display: none; } }
</style>
