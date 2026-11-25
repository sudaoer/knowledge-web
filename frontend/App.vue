<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, provide, ref, watch, watchEffect } from 'vue';
import { ApiError, request, type DirectoryEntry, type DocumentItem, type DocumentRecord, type PaperList, type PaperSummary, type ResolveResult, type SearchResult, type Workspace } from './api';
import PaperReader from './PaperReader.vue';
import CodeEditor from './editor/CodeEditor.vue';
import DocumentTree from './editor/DocumentTree.vue';
import Icon from './editor/Icon.vue';
import { appendExcerpt, changedLines, initializeTemplate, rebaseExcerpt } from './editor/documents';
import { renderDocument } from './editor/markdown';
import AppearanceDialog from './AppearanceDialog.vue';
import { appearanceKey, applyAppearance, createAppearance } from './appearance';

const ModelBrowser = defineAsyncComponent(() => import('./models/ModelBrowser.vue'));
const appearance = createAppearance();
provide(appearanceKey, appearance);
watchEffect(() => applyAppearance(appearance.settings.value));
const appearanceOpen = ref(false);

interface Route { kind: 'home' | 'library' | 'document' | 'paper' | 'directory' | 'models'; path?: string; paperId?: string; language?: string; annotationId?: string; anchor?: string; from?: string; modelId?: string }
interface ResourceView { name: string; url: string; type: 'text' | 'image' | 'other'; content: string }

function readRoute(): Route {
  const params = new URLSearchParams(location.search);
  if (params.has('paper')) return { kind: 'paper', paperId: params.get('paper')!, language: params.get('lang') ?? 'zh-CN', annotationId: params.get('annotation') ?? undefined, anchor: location.hash };
  if (params.has('doc')) return { kind: 'document', path: params.get('doc')!, anchor: location.hash };
  if (params.has('directory')) return { kind: 'directory', path: params.get('directory')!, from: params.get('from') ?? 'README.md' };
  if (params.has('model')) return { kind: 'models', modelId: params.get('model') || undefined };
  if (params.get('view') === 'models') return { kind: 'models' };
  return { kind: params.get('view') === 'library' ? 'library' : 'home' };
}

const workspace = ref<Workspace | null>(null);
const papers = ref<PaperSummary[]>([]);
const paperErrors = ref<PaperList['errors']>([]);
const route = ref<Route>(readRoute());
const sidebarOpen = ref(true);
const inspectorOpen = ref(true);
const booting = ref(true);
const loading = ref(false);
const error = ref('');
const notice = ref('');
const documentRecord = ref<DocumentRecord | null>(null);
const source = ref('');
const baseContent = ref('');
const baseRevision = ref('');
const editing = ref(false);
const saving = ref(false);
const saveError = ref('');
const syncError = ref('');
const deleted = ref(false);
const paperReader = ref<{ flushPendingEdits(): Promise<boolean>; hasPendingEdits: boolean }>();
const conflict = ref<DocumentRecord | null>(null);
const conflictOpen = ref(false);
const backlinks = ref<DocumentItem[]>([]);
const directoryEntries = ref<DirectoryEntry[]>([]);
const resourceView = ref<ResourceView | null>(null);
const libraryFilter = ref('');
const searchOpen = ref(false);
const searchQuery = ref('');
const searchResults = ref<SearchResult[]>([]);
const searching = ref(false);
const searchError = ref('');
const searchInput = ref<HTMLInputElement>();
const newOpen = ref(false);
const newTitle = ref('');
const newPath = ref('inbox/new-note.md');
const newTemplate = ref('');
const creating = ref(false);
const newError = ref('');
const insertOpen = ref(false);
const insertMarkdown = ref('');
const insertPaper = ref('');
const insertDestination = ref('');
const insertMode = ref<'existing' | 'new'>('existing');
const insertTitle = ref('');
const insertPath = ref('');
const inserting = ref(false);
const insertError = ref('');
const loginOpen = ref(false);
const password = ref('');
const loginError = ref('');
const loggingIn = ref(false);
let loadGeneration = 0;
let searchTimer: ReturnType<typeof setTimeout> | undefined;
let noticeTimer: ReturnType<typeof setTimeout> | undefined;
let searchController: AbortController | undefined;
let settingDocument = false;
let saveTimer: ReturnType<typeof setTimeout> | undefined;
let maxSaveTimer: ReturnType<typeof setTimeout> | undefined;
let retryTimer: ReturnType<typeof setTimeout> | undefined;
let syncTimer: ReturnType<typeof setInterval> | undefined;
let savePromise: Promise<boolean> | undefined;
let syncController: AbortController | undefined;
let syncing = false;
let navigationGeneration = 0;
let unmounted = false;

const dirty = computed(() => !!documentRecord.value && !documentRecord.value.readonly && source.value !== baseContent.value);
const saveState = computed(() => documentRecord.value?.readonly ? '只读' : deleted.value ? '文件已删除' : conflict.value ? '存在冲突' : saveError.value ? '保存失败' : dirty.value || saving.value ? '正在保存…' : '已保存');
const rendered = computed(() => renderDocument(source.value, documentRecord.value?.path ?? 'README.md'));
const selectedPaper = computed(() => papers.value.find(paper => paper.paper_id === route.value.paperId));
const currentTitle = computed(() => {
  if (route.value.kind === 'document') return workspace.value?.documents.find(item => item.path === route.value.path)?.title ?? route.value.path?.split('/').at(-1) ?? '知识条目';
  if (route.value.kind === 'paper') return selectedPaper.value?.title_zh || selectedPaper.value?.title || '论文阅读';
  if (route.value.kind === 'directory') return route.value.path ?? '文件目录';
  if (route.value.kind === 'models') return '模型结构';
  return route.value.kind === 'library' ? '论文书架' : '知识工作台';
});
const writableDocuments = computed(() => (workspace.value?.documents ?? []).filter(item => !item.readonly && !item.path.startsWith('templates/')));
const filteredPapers = computed(() => {
  const query = libraryFilter.value.trim().toLocaleLowerCase();
  return papers.value.filter(paper => !query || `${paper.title} ${paper.title_zh ?? ''} ${paper.creators} ${paper.tags.join(' ')}`.toLocaleLowerCase().includes(query));
});
const metadataEntries = computed(() => Object.entries(documentRecord.value?.metadata ?? {}).filter(([key]) => !['标题', 'title'].includes(key)));
const conflictChanges = computed(() => conflict.value ? changedLines(baseContent.value, conflict.value.content) : []);
const recentDocuments = computed(() => writableDocuments.value.filter(item => !item.path.endsWith('README.md')).slice(0, 6));

function describeError(caught: unknown): string { return caught instanceof Error ? caught.message : '操作失败，请重试。'; }
function toast(message: string): void {
  notice.value = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { notice.value = ''; }, 5000);
}
function metadataText(value: unknown): string { return Array.isArray(value) ? value.join('、') : typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value ?? ''); }
function paperAuthors(paper: PaperSummary): string { return Array.isArray(paper.creators) ? paper.creators.join(' · ') : paper.creators; }
function formatDate(value: string): string { return value ? value.slice(0, 4) : '日期未提供'; }

function clearSaveTimers(): void {
  clearTimeout(saveTimer);
  clearTimeout(maxSaveTimer);
  clearTimeout(retryTimer);
  saveTimer = maxSaveTimer = retryTimer = undefined;
}

function scheduleSave(): void {
  if (settingDocument || unmounted || conflict.value || deleted.value) return;
  if (!dirty.value) {
    if (!saving.value) { clearSaveTimers(); saveError.value = ''; }
    return;
  }
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => { void saveDocument(); }, 500);
  maxSaveTimer ??= setTimeout(() => { void saveDocument(); }, 2000);
}
watch(source, scheduleSave, { flush: 'sync' });

function setDocument(record: DocumentRecord): void {
  clearSaveTimers();
  settingDocument = true;
  documentRecord.value = record;
  baseContent.value = record.content;
  baseRevision.value = record.revision;
  source.value = record.content;
  saveError.value = '';
  deleted.value = false;
  conflict.value = null;
  conflictOpen.value = false;
  settingDocument = false;
}

function clearLegacyDrafts(): void {
  try {
    const keys = Array.from({ length: localStorage.length }, (_, index) => localStorage.key(index));
    for (const key of keys) {
      if (key?.startsWith('knowledge-web:draft:') || key?.startsWith('knowledge-annotation-draft:')) localStorage.removeItem(key);
    }
  } catch { /* 浏览器存储不可用不影响文件编辑。 */ }
}

async function refreshWorkspace(): Promise<void> {
  workspace.value = await request<Workspace>('/api/workspace');
}

async function bootstrap(): Promise<void> {
  if (!await flushPendingEdits()) return;
  booting.value = true;
  error.value = '';
  const results = await Promise.allSettled([refreshWorkspace(), request<PaperList>('/api/papers')]);
  const paperResult = results[1];
  if (paperResult.status === 'fulfilled') { papers.value = paperResult.value.papers; paperErrors.value = paperResult.value.errors; }
  const failed = results.find(result => result.status === 'rejected');
  const initializationError = failed?.status === 'rejected' ? describeError(failed.reason) : '';
  booting.value = false;
  if (workspace.value) await loadRoute(route.value);
  if (initializationError) error.value = [initializationError, error.value].filter(Boolean).join('；');
}

function routeUrl(target: Route): string {
  const params = new URLSearchParams();
  if (target.kind === 'document') params.set('doc', target.path!);
  if (target.kind === 'paper') {
    params.set('paper', target.paperId!);
    params.set('lang', target.language ?? 'zh-CN');
    if (target.annotationId) params.set('annotation', target.annotationId);
  }
  if (target.kind === 'library') params.set('view', 'library');
  if (target.kind === 'directory') { params.set('directory', target.path!); params.set('from', target.from ?? 'README.md'); }
  if (target.kind === 'models') {
    if (target.modelId) params.set('model', target.modelId);
    else params.set('view', 'models');
  }
  return `${location.pathname}${params.size ? `?${params.toString()}` : ''}${target.anchor ? (target.anchor.startsWith('#') ? target.anchor : `#${target.anchor}`) : ''}`;
}

async function flushPendingEdits(): Promise<boolean> {
  if (!await saveDocument()) return false;
  return await paperReader.value?.flushPendingEdits() ?? true;
}

async function navigate(target: Route, replace = false): Promise<boolean> {
  const generation = ++navigationGeneration;
  if (!await flushPendingEdits() || generation !== navigationGeneration) return false;
  const url = routeUrl(target);
  if (`${location.pathname}${location.search}${location.hash}` !== url) {
    if (replace) history.replaceState(null, '', url); else history.pushState(null, '', url);
  }
  route.value = target;
  await loadRoute(target);
  if (generation !== navigationGeneration) return false;
  if (target.kind === 'paper' && target.anchor) window.dispatchEvent(new HashChangeEvent('hashchange'));
  return true;
}

async function loadRoute(target: Route): Promise<void> {
  const generation = ++loadGeneration;
  syncController?.abort();
  loading.value = true;
  error.value = '';
  conflict.value = null;
  conflictOpen.value = false;
  resourceView.value = null;
  backlinks.value = [];
  clearSaveTimers();
  saveError.value = '';
  deleted.value = false;
  editing.value = false;
  if (target.kind === 'document') documentRecord.value = null;
  try {
    if (target.kind === 'document') {
      const record = await request<DocumentRecord>(`/api/documents?path=${encodeURIComponent(target.path!)}`);
      if (generation !== loadGeneration) return;
      setDocument(record);
      request<DocumentItem[]>(`/api/backlinks?path=${encodeURIComponent(target.path!)}`).then(items => {
        if (generation === loadGeneration) backlinks.value = items;
      }).catch(() => { /* 文档仍可独立阅读。 */ });
    } else {
      documentRecord.value = null;
      editing.value = false;
      if (target.kind === 'directory') {
        const result = await request<{ kind: string; entries: DirectoryEntry[] }>(`/api/resources?from=${encodeURIComponent(target.from ?? 'README.md')}&path=${encodeURIComponent(target.path!)}`);
        if (generation !== loadGeneration) return;
        directoryEntries.value = result.entries;
      }
    }
    if (generation === loadGeneration) {
      document.title = `${currentTitle.value} · 知页`;
      loading.value = false;
      if (target.kind === 'document' && target.anchor) await scrollToAnchor(target.anchor);
    }
  } catch (caught) { if (generation === loadGeneration) error.value = describeError(caught); }
  finally { if (generation === loadGeneration) loading.value = false; }
}

function openDocument(path: string): void { void navigate({ kind: 'document', path }); }
function openPaper(paperId: string, anchor?: string, annotationId?: string): void { void navigate({ kind: 'paper', paperId, language: 'zh-CN', anchor, annotationId }); }
function openModel(modelId?: string): void { void navigate({ kind: 'models', modelId }); }
async function onPopstate(): Promise<void> {
  const generation = ++navigationGeneration;
  const target = readRoute();
  const saved = await flushPendingEdits();
  if (generation !== navigationGeneration) return;
  if (!saved) {
    history.pushState(null, '', routeUrl(route.value));
    return;
  }
  route.value = target;
  await loadRoute(target);
}

async function scrollToAnchor(anchor: string): Promise<void> {
  await nextTick();
  let id = anchor.replace(/^#/, '');
  try { id = decodeURIComponent(id); } catch { /* 保留原锚点。 */ }
  document.getElementById(id)?.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

async function followLink(href: string, from?: string): Promise<void> {
  if (href.startsWith('#')) {
    history.replaceState(null, '', `${location.pathname}${location.search}${href}`);
    if (route.value.kind === 'paper') window.dispatchEvent(new HashChangeEvent('hashchange'));
    else await scrollToAnchor(href);
    return;
  }
  if (href.startsWith('/?') || href.startsWith('?')) {
    const url = new URL(href, location.href);
    const params = url.searchParams;
    if (params.has('paper')) { await navigate({ kind: 'paper', paperId: params.get('paper')!, language: params.get('lang') ?? 'zh-CN', annotationId: params.get('annotation') ?? undefined, anchor: url.hash }); return; }
    if (params.has('doc')) { await navigate({ kind: 'document', path: params.get('doc')!, anchor: url.hash }); return; }
    if (params.has('model') || params.get('view') === 'models') { await navigate({ kind: 'models', modelId: params.get('model') || undefined }); return; }
  }
  const fromPath = from ?? (route.value.kind === 'paper' ? `library/papers/${route.value.paperId}/paper.${route.value.language === 'en' ? 'en' : 'zh-CN'}.md` : documentRecord.value?.path ?? route.value.from ?? 'README.md');
  try {
    const resolved = await request<ResolveResult>(`/api/resolve?from=${encodeURIComponent(fromPath)}&href=${encodeURIComponent(href)}`);
    if (resolved.kind === 'document' && resolved.path) await navigate({ kind: 'document', path: resolved.path, anchor: resolved.anchor });
    else if (resolved.kind === 'paper' && resolved.paper_id) await navigate({ kind: 'paper', paperId: resolved.paper_id, language: resolved.language ?? 'zh-CN', anchor: resolved.anchor });
    else if (resolved.kind === 'model' && resolved.model_id) await navigate({ kind: 'models', modelId: resolved.model_id });
    else if (resolved.kind === 'annotation' && resolved.annotation_id) {
      const result = await request<{ annotation: { paper_id: string }; current_paper_id?: string }>(`/api/annotations/${encodeURIComponent(resolved.annotation_id)}`);
      await navigate({ kind: 'paper', paperId: result.current_paper_id ?? result.annotation.paper_id, language: 'zh-CN', annotationId: resolved.annotation_id });
    } else if (resolved.kind === 'directory') await navigate({ kind: 'directory', path: resolved.path ?? href, from: 'README.md' });
    else if (resolved.kind === 'resource') await openResource(resolved.path ? 'README.md' : fromPath, resolved.path ?? href);
    else if (resolved.kind === 'external' && resolved.href) window.open(resolved.href, '_blank', 'noopener,noreferrer');
    else toast(resolved.message ?? '此链接暂时无法打开。');
  } catch (caught) { toast(describeError(caught)); }
}

function onMarkdownClick(event: MouseEvent): void {
  const target = event.target instanceof Element ? event.target.closest('a') : null;
  if (!target) return;
  const href = target.getAttribute('href');
  if (!href) return;
  event.preventDefault();
  void followLink(href);
}

async function openResource(from: string, path: string): Promise<void> {
  const url = `/api/resources?from=${encodeURIComponent(from)}&path=${encodeURIComponent(path)}`;
  const response = await fetch(url, { credentials: 'same-origin' });
  if (!response.ok) {
    if (response.status === 401) loginOpen.value = true;
    let message = '资源读取失败。';
    try { message = (await response.json() as { detail: string }).detail; } catch { /* 使用默认说明。 */ }
    throw new Error(message);
  }
  const type = response.headers.get('content-type') ?? '';
  const view: ResourceView = { name: path.split('/').at(-1) ?? path, url, type: 'other', content: '' };
  if (type.startsWith('image/')) view.type = 'image';
  else if (/text\/|json|csv|xml|javascript|yaml/.test(type) || /\.(?:py|ts|tsx|js|jsonl|log|toml|ini|sh|rs|cpp|h|yaml|yml)$/i.test(path)) {
    view.type = 'text';
    view.content = await response.text();
  }
  resourceView.value = view;
}

function saveDocument(): Promise<boolean> {
  clearSaveTimers();
  if (savePromise) return savePromise;
  if (conflict.value) {
    conflictOpen.value = true;
    return Promise.resolve(false);
  }
  if (!dirty.value) return Promise.resolve(true);
  if (deleted.value) return Promise.resolve(false);
  const record = documentRecord.value;
  if (!record || record.readonly) return Promise.resolve(true);
  saving.value = true;
  savePromise = (async () => {
    while (dirty.value && !conflict.value && !deleted.value && !unmounted) {
      const submitted = source.value;
      const path = record.path;
      try {
        const result = await request<DocumentRecord>(`/api/documents?path=${encodeURIComponent(path)}`, {
          method: 'PUT', headers: { 'If-Match': `"${baseRevision.value}"` }, body: JSON.stringify({ content: submitted }),
        });
        if (documentRecord.value?.path !== path || unmounted) return false;
        settingDocument = true;
        documentRecord.value = result;
        baseContent.value = result.content;
        baseRevision.value = result.revision;
        if (source.value === submitted) source.value = result.content;
        settingDocument = false;
        saveError.value = '';
      } catch (caught) {
        saveError.value = `保存失败：${describeError(caught)}。当前编辑仍保留在页面中。`;
        if (caught instanceof ApiError && caught.status === 412) {
          try {
            const latest = await request<DocumentRecord>(`/api/documents?path=${encodeURIComponent(path)}`);
            if (documentRecord.value?.path === path && !unmounted) {
              conflict.value = latest;
              conflictOpen.value = true;
              saveError.value = '';
            }
          } catch (readError) {
            if (readError instanceof ApiError && readError.status === 404) deleted.value = true;
          }
        } else if (caught instanceof ApiError && caught.status === 404) deleted.value = true;
        return false;
      }
    }
    return !dirty.value;
  })().finally(() => {
    saving.value = false;
    savePromise = undefined;
    if (dirty.value && !conflict.value && !deleted.value && !unmounted) {
      retryTimer = setTimeout(() => { void saveDocument(); }, 2000);
    }
  });
  return savePromise;
}

function acceptMergedVersion(): void {
  if (!conflict.value || !documentRecord.value) return;
  documentRecord.value = conflict.value;
  baseContent.value = conflict.value.content;
  baseRevision.value = conflict.value.revision;
  conflict.value = null;
  conflictOpen.value = false;
  saveError.value = '';
  void saveDocument();
}

async function synchronize(): Promise<void> {
  if (syncing || booting.value || unmounted || document.hidden) return;
  syncing = true;
  const controller = new AbortController();
  syncController = controller;
  const options = { signal: controller.signal };
  const generation = loadGeneration;
  const target = { ...route.value };
  const baseline = baseRevision.value;
  const wasSaving = saving.value;
  const checks: Promise<unknown>[] = [];
  const sameRoute = (): boolean => !unmounted && generation === loadGeneration;
  checks.push(request<Workspace>('/api/workspace', options).then(value => {
    if (sameRoute()) workspace.value = value;
  }));
  checks.push(request<PaperList>('/api/papers', options).then(value => {
    if (sameRoute()) {
      papers.value = value.papers;
      paperErrors.value = value.errors;
    }
  }));
  if (target.kind === 'document' && documentRecord.value && !wasSaving) {
    const path = documentRecord.value.path;
    checks.push(request<DocumentRecord>(`/api/documents?path=${encodeURIComponent(path)}`, options).then(latest => {
      if (!sameRoute() || saving.value || baseRevision.value !== baseline) return;
      const restored = deleted.value;
      deleted.value = false;
      if (restored) saveError.value = '';
      if (latest.revision === baseline && !conflict.value) {
        if (restored) scheduleSave();
        return;
      }
      if (dirty.value || conflict.value) {
        const firstConflict = !conflict.value;
        conflict.value = latest;
        clearSaveTimers();
        if (firstConflict) conflictOpen.value = true;
      } else {
        setDocument(latest);
      }
    }).catch(caught => {
      if (!sameRoute() || saving.value || baseRevision.value !== baseline) return;
      if (caught instanceof ApiError && caught.status === 404) {
        deleted.value = true;
        clearSaveTimers();
        saveError.value = '本地文件已删除，已停止自动保存。当前内容仍保留在页面中。';
      } else throw caught;
    }));
    checks.push(request<DocumentItem[]>(`/api/backlinks?path=${encodeURIComponent(path)}`, options).then(items => {
      if (sameRoute()) backlinks.value = items;
    }));
  }
  if (target.kind === 'directory') {
    checks.push(request<{ entries: DirectoryEntry[] }>(`/api/resources?from=${encodeURIComponent(target.from ?? 'README.md')}&path=${encodeURIComponent(target.path!)}`, options).then(value => {
      if (sameRoute()) directoryEntries.value = value.entries;
    }));
  }
  const query = searchQuery.value.trim();
  if (searchOpen.value && query && !searching.value) {
    checks.push(request<SearchResult[]>(`/api/search?q=${encodeURIComponent(query)}`, options).then(value => {
      if (sameRoute() && searchQuery.value.trim() === query) searchResults.value = value;
    }));
  }
  try {
    const results = await Promise.allSettled(checks);
    if (sameRoute()) {
      const failed = results.find(result => result.status === 'rejected');
      syncError.value = failed?.status === 'rejected' ? `同步失败：${describeError(failed.reason)}` : '';
      document.title = `${currentTitle.value} · 知页`;
    }
  } finally { syncing = false; syncController = undefined; }
}

function onVisibilityChange(): void {
  if (!document.hidden) { void synchronize(); if (dirty.value) void saveDocument(); }
}

function openSearch(): void { searchOpen.value = true; void nextTick(() => searchInput.value?.focus()); }
watch(searchQuery, () => {
  clearTimeout(searchTimer);
  searchController?.abort();
  searchError.value = '';
  if (!searchQuery.value.trim()) { searchResults.value = []; searching.value = false; return; }
  searching.value = true;
  searchTimer = setTimeout(async () => {
    const controller = new AbortController();
    searchController = controller;
    try {
      const results = await request<SearchResult[]>(`/api/search?q=${encodeURIComponent(searchQuery.value.trim())}`, { signal: controller.signal });
      if (!controller.signal.aborted) searchResults.value = results;
    } catch (caught) { if (!controller.signal.aborted) searchError.value = describeError(caught); }
    finally { if (!controller.signal.aborted) searching.value = false; }
  }, 250);
});

function chooseSearchResult(result: SearchResult): void {
  searchOpen.value = false;
  if (result.kind === 'document' && result.path) openDocument(result.path);
  else if (result.paper_id) openPaper(result.paper_id, result.block_id ? `#block-${result.block_id.replace(/^block-/, '')}` : undefined, result.annotation_id);
}

function openCreate(): void {
  newError.value = '';
  newTitle.value = '';
  newPath.value = 'inbox/new-note.md';
  newTemplate.value = workspace.value?.templates.find(item => item.path.endsWith('concept-note.md'))?.path ?? workspace.value?.templates[0]?.path ?? '';
  newOpen.value = true;
}

async function createDocument(): Promise<void> {
  if (!newTitle.value.trim() || !newPath.value.trim()) { newError.value = '请填写标题与文件路径。'; return; }
  creating.value = true;
  newError.value = '';
  try {
    const template = newTemplate.value ? (await request<DocumentRecord>(`/api/documents?path=${encodeURIComponent(newTemplate.value)}`)).content : '# 新笔记\n';
    const content = initializeTemplate(template, newTitle.value.trim());
    const created = await request<DocumentRecord>('/api/documents', { method: 'POST', body: JSON.stringify({ path: newPath.value.trim(), content }) });
    await refreshWorkspace();
    newOpen.value = false;
    if (!await navigate({ kind: 'document', path: created.path })) return;
    editing.value = true;
    toast('已从模板创建条目。');
  } catch (caught) { newError.value = describeError(caught); }
  finally { creating.value = false; }
}

function openInsertNote(markdown: string, paperId: string): void {
  insertMarkdown.value = markdown;
  insertPaper.value = paperId;
  insertError.value = '';
  const paper = papers.value.find(item => item.paper_id === paperId);
  insertTitle.value = paper?.title_zh || paper?.title || paperId;
  insertPath.value = `notes/papers/${paperId}.md`;
  insertDestination.value = writableDocuments.value.find(item => item.path === insertPath.value)?.path ?? writableDocuments.value.find(item => item.path.startsWith('notes/papers/') && !item.path.endsWith('README.md'))?.path ?? writableDocuments.value[0]?.path ?? '';
  insertMode.value = insertDestination.value ? 'existing' : 'new';
  insertOpen.value = true;
}

async function insertIntoNote(): Promise<void> {
  inserting.value = true;
  insertError.value = '';
  try {
    let path = insertDestination.value;
    if (insertMode.value === 'new') {
      if (!insertTitle.value.trim() || !insertPath.value.trim()) throw new Error('请填写笔记标题与路径。');
      const templatePath = workspace.value?.templates.find(item => item.path.endsWith('paper-note.md'))?.path;
      if (!templatePath) throw new Error('知识库中未找到论文笔记模板。');
      const template = await request<DocumentRecord>(`/api/documents?path=${encodeURIComponent(templatePath)}`);
      const content = initializeTemplate(template.content, insertTitle.value.trim(), insertPaper.value, insertPath.value.trim());
      const created = await request<DocumentRecord>('/api/documents', { method: 'POST', body: JSON.stringify({ path: insertPath.value.trim(), content }) });
      path = created.path;
      await refreshWorkspace();
    }
    if (!path) throw new Error('请选择目标笔记。');
    if (!await navigate({ kind: 'document', path })) throw new Error('请先处理当前编辑。');
    if (error.value || !documentRecord.value) throw new Error(error.value || '目标笔记无法读取。');
    source.value = appendExcerpt(source.value, rebaseExcerpt(insertMarkdown.value, path));
    editing.value = true;
    insertOpen.value = false;
    if (await saveDocument()) toast('摘录已加入笔记。');
  } catch (caught) { insertError.value = describeError(caught); }
  finally { inserting.value = false; }
}

function requireLogin(): void { loginOpen.value = true; }
async function login(): Promise<void> {
  loggingIn.value = true;
  loginError.value = '';
  try {
    await request('/api/session', { method: 'POST', body: JSON.stringify({ password: password.value }) });
    password.value = '';
    loginOpen.value = false;
    await bootstrap();
  } catch (caught) { loginError.value = describeError(caught); }
  finally { loggingIn.value = false; }
}

function onKeydown(event: KeyboardEvent): void {
  if (appearanceOpen.value) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); openSearch(); }
  if (event.key === 'Escape' && !loginOpen.value) { searchOpen.value = false; newOpen.value = false; insertOpen.value = false; conflictOpen.value = false; resourceView.value = null; }
}

function beforeUnload(event: BeforeUnloadEvent): void {
  if (dirty.value || saving.value || conflict.value || paperReader.value?.hasPendingEdits) {
    event.preventDefault();
    event.returnValue = '';
  }
}

onMounted(() => {
  clearLegacyDrafts();
  window.addEventListener('popstate', onPopstate);
  window.addEventListener('keydown', onKeydown);
  window.addEventListener('beforeunload', beforeUnload);
  window.addEventListener('knowledge-auth-required', requireLogin);
  window.addEventListener('focus', onVisibilityChange);
  document.addEventListener('visibilitychange', onVisibilityChange);
  syncTimer = setInterval(() => { void synchronize(); }, 1500);
  void bootstrap();
});
onBeforeUnmount(() => {
  unmounted = true;
  loadGeneration++;
  clearSaveTimers();
  clearInterval(syncTimer);
  syncController?.abort();
  clearTimeout(searchTimer);
  clearTimeout(noticeTimer);
  searchController?.abort();
  window.removeEventListener('popstate', onPopstate);
  window.removeEventListener('keydown', onKeydown);
  window.removeEventListener('beforeunload', beforeUnload);
  window.removeEventListener('knowledge-auth-required', requireLogin);
  window.removeEventListener('focus', onVisibilityChange);
  document.removeEventListener('visibilitychange', onVisibilityChange);
});
</script>

<template>
  <div class="knowledge-shell" :class="{ 'sidebar-collapsed': !sidebarOpen }">
    <aside v-if="sidebarOpen" class="workspace-sidebar" aria-label="知识库导航">
      <button class="brand" @click="navigate({ kind: 'home' })"><span class="brand-mark"><Icon name="book" :size="25" /></span><span><strong>知页</strong><small>知识库与论文阅读</small></span></button>
      <button class="search-trigger" @click="openSearch"><Icon name="search" :size="17" /><span>搜索所有内容</span><kbd>Ctrl K</kbd></button>
      <nav class="main-nav" aria-label="主要视图">
        <button :class="{ active: route.kind === 'home' }" @click="navigate({ kind: 'home' })"><Icon name="home" :size="18" /><span>知识工作台</span></button>
        <button :class="{ active: route.kind === 'library' || route.kind === 'paper' }" @click="navigate({ kind: 'library' })"><Icon name="book" :size="18" /><span>论文书架</span><small>{{ papers.length }}</small></button>
        <button :class="{ active: route.kind === 'models' }" :aria-current="route.kind === 'models' ? 'page' : undefined" @click="openModel()"><Icon name="model" :size="18" /><span>模型结构</span></button>
      </nav>
      <div class="sidebar-section-title"><span>知识目录</span><button class="icon-button" title="新建条目" aria-label="新建条目" @click="openCreate"><Icon name="plus" :size="17" /></button></div>
      <div class="tree-scroll"><DocumentTree :documents="workspace?.documents ?? []" :selected="route.path" @select="openDocument" /><p v-if="booting" class="sidebar-hint">正在打开知识库…</p></div>
      <div class="sidebar-footer"><span class="status-dot" /><span>{{ workspace?.name ?? '本地知识库' }}</span><span class="local-label">本地文件</span></div>
    </aside>

    <main class="main-stage">
      <header class="workspace-topbar">
        <button class="icon-button" :title="sidebarOpen ? '收起侧栏' : '展开侧栏'" :aria-label="sidebarOpen ? '收起侧栏' : '展开侧栏'" @click="sidebarOpen = !sidebarOpen"><Icon name="menu" /></button>
        <div class="breadcrumb"><span>{{ route.kind === 'paper' || route.kind === 'library' ? '论文' : '知识库' }}</span><Icon name="chevron" :size="12" /><strong>{{ currentTitle }}</strong></div>
        <div class="topbar-actions">
          <template v-if="route.kind === 'document' && documentRecord">
            <span class="save-state" :class="{ unsaved: dirty }"><span v-if="dirty" class="status-dot" /><Icon v-else name="check" :size="14" />{{ saveState }}</span>
            <div class="mode-control"><button :class="{ selected: !editing }" @click="editing = false"><Icon name="eye" :size="16" />阅读</button><button v-if="!documentRecord.readonly" :class="{ selected: editing }" @click="editing = true"><Icon name="edit" :size="16" />编辑</button></div>
            <button class="icon-button" title="目录与引用" aria-label="目录与引用" :class="{ toggled: inspectorOpen }" @click="inspectorOpen = !inspectorOpen"><Icon name="list" /></button>
          </template>
          <button v-else class="button quiet compact" @click="openCreate"><Icon name="plus" :size="17" />新建条目</button>
          <button v-if="!sidebarOpen" class="icon-button" title="搜索所有内容" aria-label="搜索所有内容" @click="openSearch"><Icon name="search" /></button>
          <button class="icon-button" title="个性化" aria-label="个性化" @click="appearanceOpen = true"><Icon name="palette" /></button>
        </div>
      </header>

      <div v-if="error || syncError" class="global-error" role="alert"><Icon name="alert" :size="18" /><span>{{ error || syncError }}</span><button class="text-button" @click="bootstrap">重试</button></div>
      <div v-if="booting || loading" class="loading-line" aria-label="正在读取" />

      <section v-if="route.kind === 'home'" class="home-view scroll-view">
        <div class="page-heading"><div><div class="eyebrow">个人研究空间</div><h1>知识工作台</h1><p>阅读论文，连接证据，写下理解。</p></div><button class="button primary" @click="openCreate"><Icon name="plus" :size="18" />写一条笔记</button></div>
        <div class="workspace-overview"><button @click="navigate({ kind: 'library' })"><span class="overview-icon"><Icon name="book" :size="24" /></span><span><strong>{{ papers.length }}</strong><small>篇论文</small></span><Icon name="arrow" :size="18" /></button><button @click="openDocument('README.md')"><span class="overview-icon"><Icon name="file" :size="24" /></span><span><strong>{{ workspace?.documents.length ?? 0 }}</strong><small>份知识文档</small></span><Icon name="arrow" :size="18" /></button><button @click="openSearch"><span class="overview-icon"><Icon name="search" :size="24" /></span><span><strong class="overview-word">全文检索</strong><small>知识、论文与批注</small></span><Icon name="arrow" :size="18" /></button></div>
        <section class="home-section"><div class="section-heading"><h2>继续探索</h2><button class="text-button" @click="openDocument('README.md')">知识库说明<Icon name="arrow" :size="15" /></button></div><div class="note-grid"><button v-for="item in recentDocuments" :key="item.path" class="note-card" @click="openDocument(item.path)"><Icon name="file" :size="21" /><strong>{{ item.title }}</strong><span>{{ item.path }}</span><Icon class="card-arrow" name="arrow" :size="17" /></button></div><div v-if="!recentDocuments.length && !booting" class="empty-state"><Icon name="file" :size="32" /><p>从一份模板开始，写下你的第一条知识。</p><button class="text-button" @click="openCreate">创建条目</button></div></section>
        <section class="home-section"><div class="section-heading"><h2>论文书架</h2><button class="text-button" @click="navigate({ kind: 'library' })">查看全部 {{ papers.length }} 篇<Icon name="arrow" :size="15" /></button></div><div class="paper-list-preview"><button v-for="(paper, index) in papers.slice(0, 4)" :key="paper.paper_id" @click="openPaper(paper.paper_id)"><span class="paper-number">{{ String(index + 1).padStart(2, '0') }}</span><span><strong>{{ paper.title_zh || paper.title }}</strong><small>{{ paperAuthors(paper) }}<template v-if="paper.date"> · {{ formatDate(paper.date) }}</template></small></span><Icon name="arrow" :size="19" /></button></div></section>
      </section>

      <section v-else-if="route.kind === 'library'" class="library-view scroll-view">
        <div class="page-heading"><div><div class="eyebrow">阅读与批注</div><h1>论文书架 <sup>{{ papers.length }}</sup></h1><p>中英文正文、原版 PDF 和你的阅读批注。</p></div><label class="library-filter"><Icon name="search" :size="18" /><input v-model="libraryFilter" placeholder="筛选标题、作者或标签" aria-label="筛选论文" /></label></div>
        <div v-if="paperErrors.length" class="inline-warning"><Icon name="alert" :size="17" /><details><summary>{{ paperErrors.length }} 份论文暂时无法载入</summary><p v-for="item in paperErrors" :key="item.paper_id">{{ item.paper_id }}：{{ item.message }}</p></details></div>
        <div class="library-count">{{ filteredPapers.length }} 篇论文<span>按知识库目录排列</span></div>
        <div class="paper-grid"><button v-for="(paper, index) in filteredPapers" :key="paper.paper_id" class="paper-card" @click="openPaper(paper.paper_id)"><div class="paper-card-top"><span class="paper-badge"><Icon name="book" :size="16" />论文</span><span>{{ formatDate(paper.date) }}</span></div><div class="paper-card-index">{{ String(index + 1).padStart(2, '0') }}</div><h2>{{ paper.title_zh || paper.title }}</h2><p v-if="paper.title_zh" class="paper-original-title">{{ paper.title }}</p><p class="paper-authors">{{ paperAuthors(paper) || '作者信息未提供' }}</p><div class="paper-card-bottom"><div class="tag-list"><span v-for="tag in paper.tags.slice(0, 2)" :key="tag">{{ tag }}</span><span v-if="!paper.tags.length">双语正文</span></div><span class="paper-open"><Icon name="arrow" :size="17" /></span></div></button></div>
        <div v-if="!filteredPapers.length && !booting" class="empty-state"><Icon name="book" :size="36" /><h2>{{ libraryFilter ? '没有匹配的论文' : '书架暂时为空' }}</h2><p>{{ libraryFilter ? '尝试更短的标题、作者或标签。' : '将已生成的论文 bundle 放入知识库后即可阅读。' }}</p></div>
      </section>

      <section v-else-if="route.kind === 'document' && documentRecord && !loading" class="document-stage" :class="{ 'has-inspector': inspectorOpen, 'is-editing': editing }">
        <div class="document-main">
          <div v-if="saveError || conflict" class="sync-banner" role="alert"><Icon name="alert" :size="16" /><span>{{ conflict ? '本地文件有新的修改，请核对并合并。自动保存已暂停。' : saveError }}</span><button v-if="conflict" class="text-button" @click="conflictOpen = true">核对差异</button></div>
          <div v-if="editing" class="editor-headings"><span>Markdown 源码<small>自动保存</small></span><span>实时预览</span></div>
          <div class="document-panes" :class="{ split: editing }">
            <CodeEditor v-if="editing" v-model="source" :readonly="deleted" />
            <div class="reading-pane"><div v-if="metadataEntries.length" class="document-metadata"><span v-for="([key, value]) in metadataEntries" :key="key" :title="key"><small>{{ key }}</small>{{ metadataText(value) }}</span></div><article class="markdown-document" @click="onMarkdownClick" v-html="rendered.html" /></div>
          </div>
          <div class="document-statusbar"><span><Icon name="file" :size="13" />{{ documentRecord.path }}</span><span>{{ source.length.toLocaleString() }} 字符</span></div>
        </div>
        <aside v-if="inspectorOpen" class="document-inspector" aria-label="文档目录与引用"><div class="inspector-heading"><Icon name="list" :size="17" /><h2>本页目录</h2><button class="icon-button" aria-label="关闭目录与引用" @click="inspectorOpen = false"><Icon name="close" :size="15" /></button></div><nav class="document-toc"><button v-for="heading in rendered.headings" :key="heading.id" :class="`heading-level-${heading.level}`" @click="scrollToAnchor(heading.id)">{{ heading.title }}</button><p v-if="!rendered.headings.length">正文尚无标题</p></nav><div class="inspector-heading backlink-heading"><Icon name="link" :size="17" /><h2>引用此页</h2><span>{{ backlinks.length }}</span></div><div class="backlinks"><button v-for="item in backlinks" :key="item.path" @click="openDocument(item.path)"><Icon name="file" :size="15" /><span>{{ item.title }}</span></button><p v-if="!backlinks.length">其他文档链接到此页后，会显示在这里。</p></div></aside>
      </section>

      <section v-else-if="route.kind === 'paper' && route.paperId" class="paper-stage"><PaperReader ref="paperReader" :key="route.paperId" :paper-id="route.paperId" :initial-language="route.language" :annotation-id="route.annotationId" @insert-note="openInsertNote" @navigate="followLink" /></section>

      <ModelBrowser v-else-if="route.kind === 'models' && workspace && !loginOpen" :model-id="route.modelId" @select="openModel" @navigate="followLink" />

      <section v-else-if="route.kind === 'directory'" class="directory-view scroll-view"><div class="page-heading"><div><div class="eyebrow">目录浏览</div><h1><Icon name="folder" :size="28" />{{ route.path }}</h1><p>打开子目录、知识文档和授权资源。</p></div></div><div class="directory-list"><button v-for="entry in directoryEntries" :key="entry.path" @click="followLink(entry.path, route.from)"><Icon :name="entry.is_dir ? 'folder' : 'file'" :size="21" /><span>{{ entry.name }}</span><Icon name="chevron" :size="16" /></button><p v-if="!directoryEntries.length && !loading">此目录中没有可显示的文件。</p></div></section>
    </main>

    <AppearanceDialog v-if="appearanceOpen" @close="appearanceOpen = false" />
    <div v-if="notice" class="toast" role="status"><Icon name="check" :size="17" />{{ notice }}<button class="icon-button" aria-label="关闭提示" @click="notice = ''"><Icon name="close" :size="14" /></button></div>

    <div v-if="searchOpen" class="modal-backdrop search-backdrop" @click.self="searchOpen = false"><section class="dialog search-dialog" role="dialog" aria-modal="true" aria-labelledby="search-title"><div class="search-input-row"><Icon name="search" :size="22" /><label id="search-title" class="sr-only" for="unified-search">搜索知识、论文与批注</label><input id="unified-search" ref="searchInput" v-model="searchQuery" placeholder="搜索知识、论文与批注…" autocomplete="off" /><button class="icon-button" aria-label="关闭搜索" @click="searchOpen = false"><Icon name="close" :size="20" /></button></div><div class="search-results"><p v-if="searching" class="search-hint">正在搜索…</p><p v-else-if="searchError" class="form-error">{{ searchError }}</p><template v-else-if="searchResults.length"><button v-for="(item, index) in searchResults" :key="`${item.kind}-${index}`" class="search-result" @click="chooseSearchResult(item)"><Icon :name="item.kind === 'paper' ? 'book' : item.kind === 'annotation' ? 'quote' : 'file'" :size="20" /><span><span class="search-result-kind">{{ { document: '知识文档', paper: '论文正文', annotation: '阅读批注' }[item.kind] }}</span><strong>{{ item.title }}</strong><small>{{ item.excerpt }}</small></span><Icon name="arrow" :size="16" /></button></template><div v-else class="empty-state"><Icon name="search" :size="28" /><p>{{ searchQuery ? '没有找到匹配内容。试试不同的关键词。' : '在同一个地方寻找知识、论文和阅读批注。' }}</p></div></div><div class="dialog-footnote"><span>支持中文和英文全文检索</span><span><kbd>Esc</kbd> 关闭</span></div></section></div>

    <div v-if="newOpen" class="modal-backdrop" @click.self="!creating && (newOpen = false)"><form class="dialog form-dialog" role="dialog" aria-modal="true" aria-labelledby="create-title" @submit.prevent="createDocument"><div class="dialog-header"><span class="dialog-symbol"><Icon name="plus" :size="23" /></span><button class="icon-button" type="button" aria-label="关闭新建窗口" @click="newOpen = false"><Icon name="close" /></button></div><h2 id="create-title">写一条新知识</h2><p class="dialog-description">选择现有模板，保留知识库的格式与元数据。</p><label>条目标题<input v-model="newTitle" required placeholder="例如：一个值得记录的概念" autofocus /></label><label>使用模板<select v-model="newTemplate"><option v-for="item in workspace?.templates" :key="item.path" :value="item.path">{{ item.title }} · {{ item.path }}</option><option v-if="!workspace?.templates.length" value="">空白 Markdown</option></select></label><label>文件路径<input v-model="newPath" required placeholder="knowledge/concepts/example.md" /><small>相对于知识库，使用小写英文、数字与连字符。</small></label><p v-if="newError" class="form-error" role="alert">{{ newError }}</p><footer class="dialog-actions"><button type="button" class="button" @click="newOpen = false">取消</button><button type="submit" class="button primary" :disabled="creating">{{ creating ? '创建中…' : '创建并编辑' }}</button></footer></form></div>

    <div v-if="insertOpen" class="modal-backdrop" @click.self="!inserting && (insertOpen = false)"><form class="dialog form-dialog" role="dialog" aria-modal="true" aria-labelledby="insert-title" @submit.prevent="insertIntoNote"><div class="dialog-header"><span class="dialog-symbol"><Icon name="quote" :size="24" /></span><button class="icon-button" type="button" aria-label="关闭加入笔记窗口" @click="insertOpen = false"><Icon name="close" /></button></div><h2 id="insert-title">将摘录加入笔记</h2><p class="dialog-description">摘录、评论和来源链接会直接写入目标笔记。</p><div class="tab-control"><button type="button" :class="{ selected: insertMode === 'existing' }" @click="insertMode = 'existing'">已有笔记</button><button type="button" :class="{ selected: insertMode === 'new' }" @click="insertMode = 'new'">新建论文笔记</button></div><label v-if="insertMode === 'existing'">目标笔记<select v-model="insertDestination" required><option disabled value="">选择一篇笔记</option><option v-for="item in writableDocuments" :key="item.path" :value="item.path">{{ item.title }} · {{ item.path }}</option></select></label><template v-else><label>笔记标题<input v-model="insertTitle" required /></label><label>文件路径<input v-model="insertPath" required /><small>从论文笔记模板创建，填写论文身份与来源链接。</small></label></template><details class="excerpt-preview"><summary>查看将插入的内容</summary><pre>{{ insertMarkdown }}</pre></details><p v-if="insertError" class="form-error" role="alert">{{ insertError }}</p><footer class="dialog-actions"><button type="button" class="button" @click="insertOpen = false">取消</button><button type="submit" class="button primary" :disabled="inserting">{{ inserting ? '正在准备…' : '加入笔记' }}</button></footer></form></div>

    <div v-if="conflictOpen && conflict" class="modal-backdrop"><section class="dialog conflict-dialog" role="dialog" aria-modal="true" aria-labelledby="conflict-title"><div class="dialog-header"><span class="dialog-symbol warning"><Icon name="alert" :size="23" /></span><button class="icon-button" aria-label="关闭冲突窗口，保留当前编辑" @click="conflictOpen = false"><Icon name="close" /></button></div><h2 id="conflict-title">文件已有新的修改</h2><p class="dialog-description">对照磁盘文件与编辑基线，将需要保留的内容合入右侧。确认合并后自动写入文件。</p><details class="conflict-diff"><summary>当前文件相对编辑基线的变化（{{ conflictChanges.length }} 行）</summary><div v-for="row in conflictChanges" :key="row.line" class="diff-row"><span>{{ row.line }}</span><del>{{ row.before || ' ' }}</del><ins>{{ row.after || ' ' }}</ins></div></details><div class="conflict-columns"><section><h3>当前文件 <small>只读</small></h3><pre>{{ conflict.content }}</pre></section><section><h3>合并后的内容 <small>可编辑</small></h3><CodeEditor v-model="source" label="合并后的内容" /></section></div><footer class="dialog-actions"><button class="button" @click="conflictOpen = false">稍后处理</button><button class="button primary" @click="acceptMergedVersion">确认合并</button></footer></section></div>

    <div v-if="resourceView" class="modal-backdrop" @click.self="resourceView = null"><section class="dialog resource-dialog" role="dialog" aria-modal="true" aria-labelledby="resource-title"><div class="dialog-header"><h2 id="resource-title">{{ resourceView.name }}</h2><button class="icon-button" aria-label="关闭资源" @click="resourceView = null"><Icon name="close" /></button></div><pre v-if="resourceView.type === 'text'" class="resource-text">{{ resourceView.content }}</pre><img v-else-if="resourceView.type === 'image'" class="resource-image" :src="resourceView.url" :alt="resourceView.name" /><div v-else class="empty-state"><Icon name="file" :size="36" /><p>使用浏览器打开或下载这个文件。</p></div><footer class="dialog-actions"><a class="button" :href="resourceView.url" target="_blank" rel="noopener noreferrer">在新标签页打开<Icon name="external" :size="16" /></a><a class="button primary" :href="resourceView.url" :download="resourceView.name">下载文件</a></footer></section></div>

    <div v-if="loginOpen" class="modal-backdrop login-backdrop"><form class="dialog form-dialog login-dialog" role="dialog" aria-modal="true" aria-labelledby="login-title" @submit.prevent="login"><span class="dialog-symbol"><Icon name="lock" :size="25" /></span><h2 id="login-title">打开你的知识库</h2><p class="dialog-description">输入此服务的访问口令，继续阅读和编辑。</p><label>访问口令<input v-model="password" type="password" autocomplete="current-password" required autofocus /></label><p v-if="loginError" class="form-error" role="alert">{{ loginError }}</p><button class="button primary login-submit" type="submit" :disabled="loggingIn">{{ loggingIn ? '正在验证…' : '进入知识库' }}<Icon name="arrow" :size="17" /></button></form></div>
  </div>
</template>
