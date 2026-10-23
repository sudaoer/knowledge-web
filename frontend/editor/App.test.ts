import { defineComponent } from 'vue';
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App.vue';

const editorStub = defineComponent({
  props: ['modelValue', 'label'], emits: ['update:modelValue', 'save'],
  template: '<textarea :aria-label="label || \'Markdown 源码\'" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
});
const paperStub = defineComponent({
  props: ['paperId', 'initialLanguage', 'annotationId'], emits: ['insertNote', 'navigate'],
  template: '<button data-insert @click="$emit(\'insertNote\', \'> 论文摘录\\n\\n[来源](library/papers/example/paper.en.md#block-b0001) · [批注](annotations/id.json)\', paperId)">加入笔记</button>',
});

interface SavedDocument { path: string; content: string; revision: string; readonly: boolean; metadata: Record<string, unknown> }
let wrapper: VueWrapper | undefined;
let files: Record<string, SavedDocument>;
let puts: { path: string; content: string; ifMatch: string | null }[];
let forceConflict: boolean;
let paperListFailure: boolean;
let values: Map<string, string>;

function json(value: unknown, status = 200): Response { return new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } }); }
function button(text: string) {
  const found = wrapper!.findAll('button').find(item => item.text() === text);
  if (!found) throw new Error(`未找到按钮：${text}`);
  return found;
}

beforeEach(() => {
  values = new Map();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
    removeItem: (key: string) => { values.delete(key); },
  });
  files = {
    'README.md': { path: 'README.md', content: '# 知识库\n', revision: 'root', readonly: false, metadata: {} },
    'notes/papers/example.md': { path: 'notes/papers/example.md', content: '---\n标题: 阅读笔记\n状态: 草稿\n---\n\n# 阅读笔记\n\n原始内容\n', revision: 'first', readonly: false, metadata: { 标题: '阅读笔记', 状态: '草稿' } },
    'templates/paper-note.md': { path: 'templates/paper-note.md', content: '---\n标题: ""\n论文标识: ""\n状态: 草稿\n---\n\n# 论文标题\n', revision: 'template', readonly: true, metadata: {} },
  };
  puts = [];
  forceConflict = false;
  paperListFailure = false;
  vi.stubGlobal('fetch', vi.fn(async (input: string, options?: RequestInit) => {
    const url = new URL(input, location.origin);
    const path = url.searchParams.get('path') ?? '';
    if (url.pathname === '/api/workspace') return json({ workspace_id: 'workspace', name: '测试知识库', documents: Object.values(files).filter(item => !item.path.startsWith('templates/')).map(item => ({ path: item.path, title: item.path === 'README.md' ? '知识库' : '阅读笔记', readonly: item.readonly })), templates: [{ path: 'templates/paper-note.md', title: '论文笔记', readonly: true }] });
    if (url.pathname === '/api/papers') return paperListFailure ? json({ detail: '论文书架读取失败，请重试' }, 503) : json({ papers: [{ paper_id: 'example', title: 'Example paper', title_zh: '示例论文', date: '2026', creators: ['作者'], tags: [], bundle_revision: 'bundle' }], errors: [] });
    if (url.pathname === '/api/backlinks') return json([]);
    if (url.pathname === '/api/documents' && options?.method === 'PUT') {
      const content = (JSON.parse(options.body as string) as { content: string }).content;
      puts.push({ path, content, ifMatch: new Headers(options.headers).get('If-Match') });
      if (forceConflict) {
        forceConflict = false;
        files[path] = { ...files[path]!, content: '# 服务端更新\n\n来自外部编辑器\n', revision: 'second' };
        return json({ detail: '文件已有新的修改' }, 412);
      }
      files[path] = { ...files[path]!, content, revision: 'saved' };
      return json(files[path]);
    }
    if (url.pathname === '/api/documents') return files[path] ? json(files[path]) : json({ detail: '文件不存在' }, 404);
    return json({ detail: '未配置接口' }, 404);
  }));
  history.replaceState(null, '', '/?doc=notes%2Fpapers%2Fexample.md');
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  vi.unstubAllGlobals();
  history.replaceState(null, '', '/');
});

async function mountApp(): Promise<void> {
  wrapper = mount(App, { global: { stubs: { CodeEditor: editorStub, PaperReader: paperStub } } });
  await flushPromises();
}

describe('知识库编辑流程', () => {
  it('论文接口失败的提示不会被成功加载的知识文档清除', async () => {
    paperListFailure = true;
    await mountApp();
    expect(wrapper!.find('.markdown-document').text()).toContain('原始内容');
    expect(wrapper!.find('.global-error').text()).toContain('论文书架读取失败，请重试');
  });

  it('切换文档和重新挂载后恢复草稿，手动保存时携带原始版本', async () => {
    await mountApp();
    expect(wrapper!.find('.markdown-document').text()).toContain('原始内容');
    expect(wrapper!.find('.markdown-document').text()).not.toContain('状态:');
    expect(puts).toHaveLength(0);
    await button('编辑').trigger('click');
    await wrapper!.find('textarea').setValue('# 尚未保存的笔记\n\n重要证据\n');
    expect(values.size).toBe(1);
    await button('知识工作台').trigger('click');
    await flushPromises();
    await button('阅读笔记').trigger('click');
    await flushPromises();
    expect((wrapper!.find('textarea').element as HTMLTextAreaElement).value).toContain('重要证据');
    expect(wrapper!.text()).toContain('已恢复此浏览器中尚未保存的草稿');
    wrapper!.unmount();
    wrapper = undefined;
    await mountApp();
    expect((wrapper!.find('textarea').element as HTMLTextAreaElement).value).toContain('重要证据');
    await button('保存').trigger('click');
    await flushPromises();
    expect(puts).toEqual([{ path: 'notes/papers/example.md', content: '# 尚未保存的笔记\n\n重要证据\n', ifMatch: '"first"' }]);
    expect(values.size).toBe(0);
  });

  it('412 保留本地草稿并允许手工合并，再基于最新版本保存', async () => {
    await mountApp();
    await button('编辑').trigger('click');
    await wrapper!.find('textarea').setValue('# 本地草稿\n');
    forceConflict = true;
    await button('保存').trigger('click');
    await flushPromises();
    expect(wrapper!.find('.conflict-dialog').text()).toContain('来自外部编辑器');
    const merged = '# 本地草稿\n\n来自外部编辑器\n';
    await wrapper!.find('.conflict-dialog textarea').setValue(merged);
    await button('已核对，采用当前版本').trigger('click');
    await flushPromises();
    expect(puts).toHaveLength(1);
    await button('保存').trigger('click');
    await flushPromises();
    expect(puts[1]).toEqual({ path: 'notes/papers/example.md', content: merged, ifMatch: '"second"' });
    expect(values.size).toBe(0);
  });

  it('论文摘录以目标笔记的相对路径进入草稿，等待用户保存', async () => {
    history.replaceState(null, '', '/?paper=example&lang=en');
    await mountApp();
    await wrapper!.find('[data-insert]').trigger('click');
    await wrapper!.find('form.form-dialog').trigger('submit');
    await flushPromises();
    const content = (wrapper!.find('textarea').element as HTMLTextAreaElement).value;
    expect(content).toContain('原始内容');
    expect(content).toContain('[来源](../../library/papers/example/paper.en.md#block-b0001)');
    expect(content).toContain('[批注](../../annotations/id.json)');
    expect(puts).toHaveLength(0);
    expect(location.search).toContain('doc=notes%2Fpapers%2Fexample.md');
    expect(values.size).toBe(1);
  });
});
