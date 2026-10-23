import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { appendExcerpt, changedLines, draftKey, initializeTemplate, readDraft, rebaseExcerpt, relativePath, removeDraft, saveDraft } from './drafts';

beforeEach(() => {
  const values = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
    removeItem: (key: string) => { values.delete(key); },
    clear: () => { values.clear(); },
  });
});
afterEach(() => vi.unstubAllGlobals());

describe('文档草稿', () => {
  it('按知识库与路径分别恢复内容和原始版本', () => {
    const draft = { revision: 'old-revision', base: '# 原文\r\n', content: '# 草稿\n', updatedAt: '2026-10-23T00:00:00Z' };
    expect(saveDraft('first', 'notes/a.md', draft)).toBe(true);
    expect(readDraft('first', 'notes/a.md')).toEqual(draft);
    expect(readDraft('second', 'notes/a.md')).toBeNull();
    expect(readDraft('first', 'notes/b.md')).toBeNull();
    removeDraft('first', 'notes/a.md');
    expect(readDraft('first', 'notes/a.md')).toBeNull();
  });
  it('损坏的草稿和存储容量不足不抛错', () => {
    localStorage.setItem(draftKey('w', 'a.md'), '{broken');
    expect(readDraft('w', 'a.md')).toBeNull();
    const blocked = { setItem: () => { throw new DOMException('容量不足', 'QuotaExceededError'); } } as unknown as Storage;
    expect(saveDraft('w', 'a.md', { revision: 'r', base: '', content: '保留在编辑器', updatedAt: '' }, blocked)).toBe(false);
  });
});

describe('论文摘录加入笔记', () => {
  it('为不同深度的目标笔记生成标准相对链接并保留锚点', () => {
    const markdown = '> 原文摘录\n\n[来源](library/papers/example/paper.zh-CN.md#block-b0001) · [批注](annotations/abc.json)\n[外部](https://example.com/x)';
    expect(rebaseExcerpt(markdown, 'notes/papers/example.md')).toContain('(../../library/papers/example/paper.zh-CN.md#block-b0001)');
    expect(rebaseExcerpt(markdown, 'notes/papers/example.md')).toContain('(../../annotations/abc.json)');
    expect(rebaseExcerpt(markdown, 'README.md')).toContain('(library/papers/example/paper.zh-CN.md#block-b0001)');
    expect(rebaseExcerpt(markdown, 'inbox/example.md')).toContain('(https://example.com/x)');
    expect(relativePath('notes/papers/a.md', 'notes/papers/b.md')).toBe('b.md');
  });
  it('追加摘录不覆盖笔记原文，保留中文模板字段', () => {
    const template = '---\n类型: 论文笔记\n标题: ""\n状态: 草稿\n论文标识: ""\n创建日期: "YYYY-MM-DD"\n---\n\n# 论文标题\n\n- **证据性质：论文报告**\n- 中文译文：复制后填写 `../../library/papers/<paper-id>/paper.zh-CN.md`\n';
    const initialized = initializeTemplate(template, '标题 "引用"', 'example-abc');
    expect(initialized).toContain(`标题: ${JSON.stringify('标题 "引用"')}`);
    expect(initialized).toContain('状态: 草稿');
    expect(initialized).toContain('论文标识: "example-abc"');
    expect(initialized).toContain('[中文译文](../../library/papers/example-abc/paper.zh-CN.md)');
    expect(initialized).toContain('**证据性质：论文报告**');
    expect(appendExcerpt(initialized, '> 摘录')).toBe(`${initialized.trimEnd()}\n\n> 摘录\n`);
  });
});

it('展示版本之间发生变化的行，包括新增和删除行', () => {
  expect(changedLines('a\nb\nc', 'a\nchanged')).toEqual([
    { line: 2, before: 'b', after: 'changed' }, { line: 3, before: 'c', after: '' },
  ]);
});
