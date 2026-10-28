<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from "vue";
import { getDocument, GlobalWorkerOptions, TextLayer, type PDFDocumentProxy } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

GlobalWorkerOptions.workerSrc = workerUrl;
const props = defineProps<{ paperId: string; sourceHash: string }>();
const canvas = ref<HTMLCanvasElement | null>(null);
const textContainer = ref<HTMLDivElement | null>(null);
const scrollArea = ref<HTMLDivElement | null>(null);
const pdf = shallowRef<PDFDocumentProxy | null>(null);
const loading = ref(true);
const error = ref("");
const page = ref(1);
const pageInput = ref(1);
const zoom = ref(1);
const query = ref("");
const finding = ref(false);
const searched = ref(false);
const searchProgress = ref(0);
const hitPages = ref<number[]>([]);
const hitIndex = ref(0);
const width = ref(1);
const height = ref(1);
let loadingTask: ReturnType<typeof getDocument> | undefined;
let renderTask: ReturnType<Awaited<ReturnType<PDFDocumentProxy["getPage"]>>["render"]> | undefined;
let textLayer: TextLayer | undefined;
let generation = 0;
let renderGeneration = 0;
let searchGeneration = 0;
const textCache = new Map<number, string>();
const positionKey = computed(() => `knowledge-pdf:${props.sourceHash}`);

function savePosition(): void {
  try { localStorage.setItem(positionKey.value, JSON.stringify({ page: page.value, zoom: zoom.value })); } catch { /* 浏览器存储不可用时仍可继续阅读。 */ }
}

async function load(): Promise<void> {
  const current = ++generation;
  renderGeneration++;
  searchGeneration++;
  renderTask?.cancel();
  textLayer?.cancel();
  await loadingTask?.destroy();
  pdf.value = null;
  loading.value = true;
  error.value = "";
  textCache.clear();
  hitPages.value = [];
  searched.value = false;
  try {
    const saved = JSON.parse(localStorage.getItem(positionKey.value) || "{}") as { page?: number; zoom?: number };
    page.value = Number.isInteger(saved.page) && (saved.page ?? 0) > 0 ? saved.page! : 1;
    zoom.value = typeof saved.zoom === "number" && saved.zoom >= 0.6 && saved.zoom <= 2.5 ? saved.zoom : 1;
  } catch { page.value = 1; zoom.value = 1; }
  try {
    loadingTask = getDocument({
      url: `/api/papers/${encodeURIComponent(props.paperId)}/pdf`, withCredentials: true,
      rangeChunkSize: 65536, disableAutoFetch: true, disableStream: true,
      cMapUrl: "/pdfjs/cmaps/", cMapPacked: true, standardFontDataUrl: "/pdfjs/standard_fonts/", wasmUrl: "/pdfjs/wasm/",
    });
    const loaded = await loadingTask.promise;
    if (current !== generation) return;
    pdf.value = loaded;
    page.value = Math.min(page.value, loaded.numPages);
    pageInput.value = page.value;
    loading.value = false;
    await nextTick();
    await renderPage();
  } catch (reason) {
    if (current === generation) {
      error.value = reason instanceof Error ? reason.message : "PDF 加载失败";
      loading.value = false;
    }
  }
}

async function renderPage(): Promise<void> {
  const current = ++renderGeneration;
  const previousRender = renderTask;
  previousRender?.cancel();
  textLayer?.cancel();
  await previousRender?.promise.catch(() => undefined);
  if (current !== renderGeneration) return;
  if (!pdf.value || !canvas.value || !textContainer.value) return;
  const document = pdf.value;
  try {
    const pdfPage = await document.getPage(page.value);
    if (current !== renderGeneration) return;
    const viewport = pdfPage.getViewport({ scale: zoom.value * 1.25 });
    width.value = viewport.width;
    height.value = viewport.height;
    const ratio = window.devicePixelRatio || 1;
    canvas.value.width = Math.round(viewport.width * ratio);
    canvas.value.height = Math.round(viewport.height * ratio);
    canvas.value.style.width = `${viewport.width}px`;
    canvas.value.style.height = `${viewport.height}px`;
    renderTask = pdfPage.render({ canvas: canvas.value, viewport, transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined });
    await renderTask.promise;
    if (current !== renderGeneration) return;
    textContainer.value.replaceChildren();
    textContainer.value.style.setProperty("--scale-factor", String(viewport.scale));
    textContainer.value.style.setProperty("--total-scale-factor", String(viewport.scale));
    const content = await pdfPage.getTextContent();
    if (current !== renderGeneration) return;
    textLayer = new TextLayer({ textContentSource: content, container: textContainer.value, viewport });
    await textLayer.render();
    if (current !== renderGeneration) return;
    highlightMatches();
    savePosition();
  } catch (reason) {
    if (current === renderGeneration && !(reason instanceof Error && reason.name === "RenderingCancelledException")) error.value = reason instanceof Error ? reason.message : "页面渲染失败";
  }
}

function highlightMatches(): void {
  if (!textLayer) return;
  textLayer.textDivs.forEach((div) => div.classList.remove("pdf-found"));
  const value = query.value.trim().toLocaleLowerCase();
  if (!value) return;
  const text = textLayer.textContentItemsStr.join(" ").toLocaleLowerCase();
  const spans: { start: number; end: number }[] = [];
  let cursor = 0;
  for (const value of textLayer.textContentItemsStr) { spans.push({ start: cursor, end: cursor + value.length }); cursor += value.length + 1; }
  let offset = 0;
  while (offset < text.length) {
    const index = text.indexOf(value, offset);
    if (index < 0) break;
    spans.forEach((span, position) => { if (span.start < index + value.length && span.end > index) textLayer?.textDivs[position]?.classList.add("pdf-found"); });
    offset = index + value.length;
  }
  textContainer.value?.querySelector(".pdf-found")?.scrollIntoView({ block: "center", inline: "nearest" });
}

async function search(): Promise<void> {
  const value = query.value.trim().toLocaleLowerCase();
  const current = ++searchGeneration;
  hitPages.value = [];
  searched.value = false;
  if (!pdf.value || !value) { highlightMatches(); return; }
  const document = pdf.value;
  finding.value = true;
  searchProgress.value = 0;
  error.value = "";
  try {
    for (let number = 1; number <= document.numPages; number++) {
      if (current !== searchGeneration) return;
      if (!textCache.has(number)) {
        const content = await (await document.getPage(number)).getTextContent();
        textCache.set(number, content.items.flatMap((item) => "str" in item ? [item.str] : []).join(" ").toLocaleLowerCase());
      }
      if (current !== searchGeneration) return;
      if (textCache.get(number)!.includes(value)) hitPages.value.push(number);
      searchProgress.value = number;
    }
    hitIndex.value = 0;
    searched.value = true;
    if (hitPages.value.length) {
      if (page.value === hitPages.value[0]) highlightMatches();
      else page.value = hitPages.value[0];
    } else highlightMatches();
  } catch (reason) { if (current === searchGeneration) error.value = reason instanceof Error ? reason.message : "PDF 查找失败"; }
  finally { if (current === searchGeneration) finding.value = false; }
}

function changeHit(delta: number): void {
  if (!hitPages.value.length) return;
  hitIndex.value = (hitIndex.value + delta + hitPages.value.length) % hitPages.value.length;
  page.value = hitPages.value[hitIndex.value];
  highlightMatches();
}

function goPage(): void { page.value = Math.max(1, Math.min(pdf.value?.numPages ?? 1, Number(pageInput.value) || 1)); pageInput.value = page.value; }
watch(page, () => { pageInput.value = page.value; scrollArea.value?.scrollTo({ top: 0 }); void renderPage(); });
watch(zoom, () => void renderPage());
watch(() => [props.paperId, props.sourceHash], () => void load(), { immediate: true });
onBeforeUnmount(() => { generation++; renderGeneration++; searchGeneration++; renderTask?.cancel(); textLayer?.cancel(); void loadingTask?.destroy(); });
</script>

<template>
  <div class="pdf-viewer">
    <div v-if="loading" class="pdf-message" role="status">正在加载原 PDF…</div>
    <div v-if="error" class="pdf-message pdf-error" role="alert">{{ error }} <button type="button" @click="load">重新加载</button></div>
    <template v-if="pdf">
      <div class="pdf-toolbar">
        <div class="pdf-pagination">
          <button type="button" aria-label="上一页" :disabled="page <= 1" @click="page--">←</button>
          <form @submit.prevent="goPage"><label>页码 <input v-model.number="pageInput" type="number" min="1" :max="pdf.numPages" @change="goPage"></label><span> / {{ pdf.numPages }}</span></form>
          <button type="button" aria-label="下一页" :disabled="page >= pdf.numPages" @click="page++">→</button>
          <label>缩放 <select v-model.number="zoom"><option v-for="value in [0.6, 0.75, 1, 1.25, 1.5, 2, 2.5]" :key="value" :value="value">{{ Math.round(value * 100) }}%</option></select></label>
        </div>
        <form class="pdf-search" @submit.prevent="search"><input v-model="query" aria-label="查找 PDF 文字" type="search" placeholder="查找原文"><button type="submit" :disabled="finding">查找</button></form>
        <span v-if="finding" role="status">正在查找 {{ searchProgress }} / {{ pdf.numPages }} 页</span>
        <div v-else-if="searched" class="pdf-hits"><span v-if="!hitPages.length">未找到匹配文字</span><template v-else><button type="button" @click="changeHit(-1)">上一处</button><span>{{ hitIndex + 1 }} / {{ hitPages.length }} 个匹配页面</span><button type="button" @click="changeHit(1)">下一处</button></template></div>
      </div>
      <div ref="scrollArea" class="pdf-scroll">
        <div class="pdf-sheet" :style="{ width: `${width}px`, height: `${height}px` }">
          <canvas ref="canvas" :aria-label="`原 PDF 第 ${page} 页`" />
          <div ref="textContainer" class="pdf-text-layer" />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.pdf-viewer { min-width: 0; min-height: 0; height: 100%; display: flex; flex-direction: column; background: var(--surface-alt); color: var(--ink); }
.pdf-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: .65rem 1.2rem; padding: .75rem 1rem; background: var(--surface); border-bottom: 1px solid var(--line); font-size: .8rem; }
.pdf-pagination, .pdf-pagination form, .pdf-search, .pdf-hits { display: flex; align-items: center; gap: .4rem; }
.pdf-toolbar button, .pdf-toolbar input, .pdf-toolbar select { border: 1px solid var(--line); border-radius: 5px; background: var(--surface); color: var(--ink); padding: .35rem .45rem; font: inherit; }
.pdf-toolbar button { cursor: pointer; }
.pdf-toolbar button:hover { background: var(--hover); }
.pdf-toolbar input::placeholder { color: var(--faint); }
.pdf-toolbar button:disabled { opacity: .4; cursor: default; }
.pdf-pagination input { width: 4rem; }
.pdf-search input { width: 11rem; }
.pdf-scroll { min-height: 0; flex: 1; overflow: auto; padding: 1.5rem; }
.pdf-sheet { position: relative; background: white; margin: 0 auto; box-shadow: 0 4px 16px var(--shadow); }
.pdf-sheet canvas { display: block; }
.pdf-text-layer { position: absolute; text-align: initial; inset: 0; overflow: clip; line-height: 1; text-size-adjust: none; forced-color-adjust: none; transform-origin: 0 0; z-index: 2; --min-font-size: 1; --text-scale-factor: calc(var(--total-scale-factor) * var(--min-font-size)); --min-font-size-inv: calc(1 / var(--min-font-size)); }
.pdf-text-layer :deep(span), .pdf-text-layer :deep(br) { color: transparent; position: absolute; white-space: pre; cursor: text; transform-origin: 0 0; }
.pdf-text-layer :deep(> :not(.markedContent)), .pdf-text-layer :deep(.markedContent span:not(.markedContent)) { z-index: 1; --font-height: 0; --scale-x: 1; --rotate: 0deg; font-size: calc(var(--text-scale-factor) * var(--font-height)); transform: rotate(var(--rotate)) scaleX(var(--scale-x)) scale(var(--min-font-size-inv)); }
.pdf-text-layer :deep(.markedContent) { display: contents; }
.pdf-text-layer :deep(::selection) { background: #a8c8e866; }
.pdf-text-layer :deep(.pdf-found) { background: #f7d35888; border-radius: 2px; }
.pdf-message { margin: 2rem; line-height: 1.8; }
.pdf-error { color: var(--danger); }
</style>
