import { defineComponent } from 'vue';
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App.vue';

const editorStub = defineComponent({
  props: ['modelValue', 'label'], emits: ['update:modelValue'],
  template: '<textarea :aria-label="label || \'Markdown 源码\'" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
});
let paperPending: boolean;
let paperFlush: ReturnType<typeof vi.fn<() => Promise<boolean>>>;
const paperStub = defineComponent({
  props: ['paperId', 'initialLanguage', 'annotationId'], emits: ['insertNote', 'navigate'],
  setup(_props, { expose }) {
    expose({ flushPendingEdits: () => paperFlush(), get hasPendingEdits() { return paperPending; } });
  },
  template: '<button data-insert @click="$emit(\'insertNote\', \'> 论文摘录\\n\\n[来源](library/papers/example/paper.en.md#block-b0001) · [批注](annotations/id.json)\', paperId)">加入笔记</button>',
});

interface SavedDocument { path: string; content: string; revision: string; readonly: boolean; metadata: Record<string, unknown> }
const notePath = 'notes/papers/example.md';
let wrapper: VueWrapper | undefined;
let files: Record<string, SavedDocument>;
let puts: { path: string; content: string; ifMatch: string | null }[];
let forceConflict: boolean;
let writeFailure: boolean;
let paperListFailure: boolean;
let values: Map<string, string>;
let nextPutResponse: ((response: Response) => Promise<Response>) | undefined;
let nextReadResponse: Promise<Response> | undefined;
let documentReads: number;

function json(value: unknown, status = 200): Response { return new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } }); }
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}
function button(text: string) {
  const found = wrapper!.findAll('button').find(item => item.text() === text);
  if (!found) throw new Error(`未找到按钮：${text}`);
  return found;
}
function editorValue(): string { return (wrapper!.get('textarea').element as HTMLTextAreaElement).value; }
async function tick(milliseconds: number): Promise<void> { await vi.advanceTimersByTimeAsync(milliseconds); await flushPromises(); }
async function edit(content: string): Promise<void> {
  if (!wrapper!.find('textarea').exists()) await button('编辑').trigger('click');
  await wrapper!.get('textarea').setValue(content);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
  Object.defineProperty(document, 'hidden', { configurable: true, value: false });
  values = new Map();
  vi.stubGlobal('localStorage', {
    get length() { return values.size; },
    key: (index: number) => [...values.keys()][index] ?? null,
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
    removeItem: (key: string) => { values.delete(key); },
  });
  files = {
    'README.md': { path: 'README.md', content: '# 知识库\n', revision: 'root', readonly: false, metadata: { 标题: '知识库' } },
    [notePath]: { path: notePath, content: '---\n标题: 阅读笔记\n---\n\n# 阅读笔记\n\n原始内容\n', revision: 'first', readonly: false, metadata: { 标题: '阅读笔记' } },
    'templates/paper-note.md': { path: 'templates/paper-note.md', content: '---\n标题: ""\n论文标识: ""\n---\n\n# 论文标题\n', revision: 'template', readonly: true, metadata: {} },
  };
  puts = [];
  forceConflict = false;
  writeFailure = false;
  paperListFailure = false;
  nextPutResponse = undefined;
  nextReadResponse = undefined;
  documentReads = 0;
  paperPending = false;
  paperFlush = vi.fn(async () => true);
  vi.stubGlobal('fetch', vi.fn(async (input: string, options?: RequestInit) => {
    const url = new URL(input, location.origin);
    const path = url.searchParams.get('path') ?? '';
    if (url.pathname === '/api/workspace') return json({ workspace_id: 'workspace', name: '测试知识库', documents: Object.values(files).filter(item => !item.path.startsWith('templates/')).map(item => ({ path: item.path, title: String(item.metadata.标题 ?? item.path), readonly: item.readonly })), templates: [{ path: 'templates/paper-note.md', title: '论文笔记', readonly: true }] });
    if (url.pathname === '/api/papers') return paperListFailure ? json({ detail: '论文书架读取失败，请重试' }, 503) : json({ papers: [{ paper_id: 'example', title: 'Example paper', title_zh: '示例论文', date: '2026', creators: ['作者'], tags: [], bundle_revision: 'bundle' }], errors: [] });
    if (url.pathname === '/api/backlinks') return json([]);
    if (url.pathname === '/api/documents' && options?.method === 'PUT') {
      const content = (JSON.parse(options.body as string) as { content: string }).content;
      const ifMatch = new Headers(options.headers).get('If-Match');
      puts.push({ path, content, ifMatch });
      if (writeFailure) return json({ detail: '连接中断' }, 503);
      if (!files[path]) return json({ detail: '文件不存在' }, 404);
      if (forceConflict) {
        forceConflict = false;
        files[path] = { ...files[path]!, content: '# 服务端更新\n\n来自外部编辑器\n', revision: 'second' };
      }
      if (ifMatch !== `"${files[path]!.revision}"`) return json({ detail: '文件已有新的修改' }, 412);
      files[path] = { ...files[path]!, content, revision: `saved-${puts.length}` };
      const response = json(files[path]);
      const delay = nextPutResponse;
      nextPutResponse = undefined;
      return delay ? await delay(response) : response;
    }
    if (url.pathname === '/api/documents') {
      documentReads++;
      const delayed = nextReadResponse;
      nextReadResponse = undefined;
      return delayed ? await delayed : files[path] ? json(files[path]) : json({ detail: '文件不存在' }, 404);
    }
    return json({ detail: '未配置接口' }, 404);
  }));
  history.replaceState(null, '', `/?doc=${encodeURIComponent(notePath)}`);
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  history.replaceState(null, '', '/');
});

async function mountApp(): Promise<void> {
  wrapper = mount(App, { global: { stubs: { CodeEditor: editorStub, PaperReader: paperStub } } });
  await flushPromises();
}

describe('知识库实时保存', () => {
  it('论文接口失败的提示不会被成功加载的知识文档清除', async () => {
    paperListFailure = true;
    await mountApp();
    expect(wrapper!.find('.markdown-document').text()).toContain('原始内容');
    expect(wrapper!.find('.global-error').text()).toContain('论文书架读取失败，请重试');
  });

  it('停笔 500 毫秒后携带版本自动写盘，无手动保存按钮', async () => {
    await mountApp();
    expect(puts).toHaveLength(0);
    expect(wrapper!.findAll('button').some(item => item.text() === '保存')).toBe(false);
    await edit('# 新笔记\n\n重要证据\n');
    await tick(499);
    expect(puts).toHaveLength(0);
    await tick(1);
    expect(puts).toEqual([{ path: notePath, content: '# 新笔记\n\n重要证据\n', ifMatch: '"first"' }]);
    expect(wrapper!.text()).toContain('已保存');
    expect(values.size).toBe(0);
    wrapper!.unmount();
    wrapper = undefined;
    await mountApp();
    expect(wrapper!.get('.markdown-document').text()).toContain('重要证据');
  });

  it('持续输入时两秒内仍会写盘，并最终保存最后一次输入', async () => {
    await mountApp();
    for (let index = 0; index < 6; index++) {
      await edit(`# 持续输入 ${index}\n`);
      await tick(400);
      if (index === 4) expect(puts.length).toBeGreaterThanOrEqual(1);
    }
    await tick(500);
    expect(files[notePath]!.content).toBe('# 持续输入 5\n');
  });

  it('保存请求串行执行，晚到的成功响应不覆盖后续输入', async () => {
    await mountApp();
    const responseGate = deferred<void>();
    nextPutResponse = async response => { await responseGate.promise; return response; };
    await edit('# 第一版\n');
    await tick(500);
    expect(puts).toHaveLength(1);
    await edit('# 第二版\n');
    await tick(600);
    expect(puts).toHaveLength(1);
    expect(editorValue()).toBe('# 第二版\n');
    responseGate.resolve();
    await flushPromises();
    await tick(500);
    expect(puts).toEqual([
      { path: notePath, content: '# 第一版\n', ifMatch: '"first"' },
      { path: notePath, content: '# 第二版\n', ifMatch: '"saved-1"' },
    ]);
    expect(editorValue()).toBe('# 第二版\n');
    expect(files[notePath]!.content).toBe('# 第二版\n');
  });

  it('切换页面前立即完成待保存内容', async () => {
    await mountApp();
    await edit('# 导航前的修改\n');
    await button('知识工作台').trigger('click');
    await flushPromises();
    expect(files[notePath]!.content).toBe('# 导航前的修改\n');
    expect(location.search).toBe('');
    await button('阅读笔记').trigger('click');
    await flushPromises();
    expect(wrapper!.get('.markdown-document').text()).toContain('导航前的修改');
  });

  it('导航等待写盘时以后退事件的最新目标为准', async () => {
    await mountApp();
    const responseGate = deferred<void>();
    nextPutResponse = async response => { await responseGate.promise; return response; };
    await edit('# 切换前待写入的内容\n');
    await button('知识工作台').trigger('click');
    await flushPromises();
    expect(puts).toHaveLength(1);
    expect(location.search).toContain(encodeURIComponent(notePath));
    history.pushState(null, '', '/?doc=README.md');
    window.dispatchEvent(new PopStateEvent('popstate'));
    await flushPromises();
    expect(puts).toHaveLength(1);
    responseGate.resolve();
    await flushPromises();
    expect(location.search).toBe('?doc=README.md');
    expect(wrapper!.get('.document-statusbar').text()).toContain('README.md');
    expect(wrapper!.get('.markdown-document').text()).toBe('知识库');
    expect(wrapper!.find('.home-view').exists()).toBe(false);
    expect(files[notePath]!.content).toBe('# 切换前待写入的内容\n');
  });

  it('保存失败时阻止导航，保留编辑并在恢复后自动重试', async () => {
    await mountApp();
    writeFailure = true;
    await edit('# 连接中断时的编辑\n');
    await button('知识工作台').trigger('click');
    await flushPromises();
    expect(location.search).toContain(encodeURIComponent(notePath));
    expect(editorValue()).toBe('# 连接中断时的编辑\n');
    expect(wrapper!.text()).toContain('保存失败');
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    writeFailure = false;
    await tick(3000);
    expect(files[notePath]!.content).toBe('# 连接中断时的编辑\n');
    expect(wrapper!.text()).toContain('已保存');
  });

  it('412 暂停写入和导航，确认合并后基于磁盘新版本继续保存', async () => {
    await mountApp();
    await edit('# 网页编辑\n');
    forceConflict = true;
    await tick(500);
    expect(wrapper!.get('.conflict-dialog').text()).toContain('来自外部编辑器');
    await button('知识工作台').trigger('click');
    await flushPromises();
    expect(location.search).toContain(encodeURIComponent(notePath));
    await tick(3000);
    expect(puts).toHaveLength(1);
    const merged = '# 网页编辑\n\n来自外部编辑器\n';
    await wrapper!.get('.conflict-dialog textarea').setValue(merged);
    await button('确认合并').trigger('click');
    await flushPromises();
    await tick(500);
    expect(puts[1]).toEqual({ path: notePath, content: merged, ifMatch: '"second"' });
    expect(files[notePath]!.content).toBe(merged);
  });

  it('合并内容改回原始基线后仍保留冲突，确认前不应用磁盘版本', async () => {
    await mountApp();
    const original = files[notePath]!.content;
    await edit('# 网页中的修改\n');
    forceConflict = true;
    await tick(500);
    await wrapper!.get('.conflict-dialog textarea').setValue(original);
    await tick(3000);
    expect(wrapper!.find('.conflict-dialog').exists()).toBe(true);
    expect((wrapper!.get('.conflict-dialog textarea').element as HTMLTextAreaElement).value).toBe(original);
    expect(wrapper!.get('.conflict-dialog').text()).toContain('来自外部编辑器');
    expect(puts).toHaveLength(1);
    await button('知识工作台').trigger('click');
    await flushPromises();
    expect(location.search).toContain(encodeURIComponent(notePath));
    await button('确认合并').trigger('click');
    await flushPromises();
    expect(puts[1]).toEqual({ path: notePath, content: original, ifMatch: '"second"' });
    expect(files[notePath]!.content).toBe(original);
  });

  it('论文摘录以相对来源链接加入笔记并立即写盘', async () => {
    history.replaceState(null, '', '/?paper=example&lang=en');
    await mountApp();
    await wrapper!.get('[data-insert]').trigger('click');
    await wrapper!.get('form.form-dialog').trigger('submit');
    await flushPromises();
    const content = files[notePath]!.content;
    expect(content).toContain('原始内容');
    expect(content).toContain('[来源](../../library/papers/example/paper.en.md#block-b0001)');
    expect(content).toContain('[批注](../../annotations/id.json)');
    expect(puts).toHaveLength(1);
    expect(location.search).toContain(encodeURIComponent(notePath));
    expect(values.size).toBe(0);
  });

  it('论文组件未能完成写入时保留论文页面', async () => {
    history.replaceState(null, '', '/?paper=example&lang=en');
    await mountApp();
    paperPending = true;
    paperFlush.mockResolvedValue(false);
    await button('知识工作台').trigger('click');
    await flushPromises();
    expect(paperFlush).toHaveBeenCalled();
    expect(location.search).toContain('paper=example');
    expect(wrapper!.find('[data-insert]').exists()).toBe(true);
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
  });

  it('清除旧草稿而不恢复其内容，保留外观与阅读位置', async () => {
    values.set(`knowledge-web:draft:workspace:${encodeURIComponent(notePath)}`, JSON.stringify({ revision: 'first', base: '', content: '旧的未写入内容', updatedAt: '' }));
    values.set('knowledge-annotation-draft:example', '{}');
    values.set('knowledge-appearance:v1', JSON.stringify({ theme: 'dark' }));
    values.set('knowledge-reading:users/1:item:attachment', '{"block":"b0001"}');
    await mountApp();
    expect(wrapper!.get('.markdown-document').text()).toContain('原始内容');
    expect(wrapper!.text()).not.toContain('旧的未写入内容');
    expect([...values.keys()].sort()).toEqual(['knowledge-appearance:v1', 'knowledge-reading:users/1:item:attachment']);
    expect(puts).toHaveLength(0);
  });
});

describe('知识库本地文件同步', () => {
  it('轮询加载本地正文与目录的修改、新建、重命名和删除', async () => {
    await mountApp();
    await button('编辑').trigger('click');
    files[notePath] = { ...files[notePath]!, content: '# 本地新正文\n', revision: 'external', metadata: { 标题: '本地新标题' } };
    files['notes/new.md'] = { path: 'notes/new.md', content: '# 新增文件\n', revision: 'new', readonly: false, metadata: { 标题: '新增文件' } };
    await tick(1500);
    expect(editorValue()).toBe('# 本地新正文\n');
    expect(wrapper!.text()).toContain('本地新标题');
    expect(wrapper!.text()).toContain('新增文件');
    expect(puts).toHaveLength(0);
    files['notes/renamed.md'] = { ...files['notes/new.md']!, path: 'notes/renamed.md', metadata: { 标题: '更名文件' } };
    delete files['notes/new.md'];
    await tick(1500);
    expect(wrapper!.text()).toContain('更名文件');
    expect(wrapper!.text()).not.toContain('新增文件');
    delete files['notes/renamed.md'];
    await tick(1500);
    expect(wrapper!.text()).not.toContain('更名文件');
  });

  it('本地删除当前文件后提示并停止写入，不重新创建文件', async () => {
    await mountApp();
    await button('编辑').trigger('click');
    delete files[notePath];
    await tick(1500);
    expect(wrapper!.text()).toContain('删除');
    if (wrapper!.find('textarea').exists()) await wrapper!.get('textarea').setValue('# 删除后的输入\n');
    await tick(3000);
    expect(files[notePath]).toBeUndefined();
    expect(puts).toHaveLength(0);
  });

  it('删除的文件以同一内容和版本恢复后清除提示并继续写入待保存编辑', async () => {
    await mountApp();
    const original = { ...files[notePath]! };
    await tick(1250);
    await edit('# 等待写入的修改\n');
    delete files[notePath];
    await tick(250);
    expect(wrapper!.text()).toContain('本地文件已删除');
    expect(editorValue()).toBe('# 等待写入的修改\n');
    await tick(1000);
    expect(puts).toHaveLength(0);
    files[notePath] = original;
    await tick(1000);
    expect(wrapper!.text()).not.toContain('本地文件已删除');
    expect(wrapper!.text()).not.toContain('文件已删除');
    expect(puts).toEqual([{ path: notePath, content: '# 等待写入的修改\n', ifMatch: '"first"' }]);
    expect(files[notePath]!.content).toBe('# 等待写入的修改\n');
    expect(wrapper!.text()).toContain('已保存');
  });

  it('晚到的轮询结果不覆盖刚完成的保存或制造冲突', async () => {
    await mountApp();
    const stale = json(files[notePath]);
    const responseGate = deferred<Response>();
    nextReadResponse = responseGate.promise;
    await tick(1500);
    await edit('# 保存的新版本\n');
    await tick(500);
    expect(files[notePath]!.content).toBe('# 保存的新版本\n');
    responseGate.resolve(stale);
    await flushPromises();
    expect(editorValue()).toBe('# 保存的新版本\n');
    expect(wrapper!.find('.conflict-dialog').exists()).toBe(false);
    await tick(1500);
    expect(puts).toHaveLength(1);
  });

  it('隐藏页面暂停轮询，重新聚焦时立即反映磁盘变化', async () => {
    await mountApp();
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' });
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    const previousReads = documentReads;
    files[notePath] = { ...files[notePath]!, content: '# 后台期间的本地变化\n', revision: 'external' };
    await tick(3000);
    expect(documentReads).toBe(previousReads);
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
    Object.defineProperty(document, 'hidden', { configurable: true, value: false });
    window.dispatchEvent(new Event('focus'));
    await flushPromises();
    expect(wrapper!.get('.markdown-document').text()).toContain('后台期间的本地变化');
  });
});
