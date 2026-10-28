import { mount, type VueWrapper } from '@vue/test-utils';
import { nextTick } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { redo, undo } from '@codemirror/commands';
import { EditorView } from '@codemirror/view';
import { appearanceKey, createAppearance, type Appearance } from '../appearance';
import CodeEditor from './CodeEditor.vue';

let wrapper: VueWrapper | undefined;
let appearance: Appearance;

beforeEach(() => {
  const values = new Map<string, string>();
  appearance = createAppearance({
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); },
    removeItem: key => { values.delete(key); },
  });
  vi.spyOn(window, 'requestAnimationFrame').mockReturnValue(1);
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {});
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = undefined;
  vi.restoreAllMocks();
});

function openEditor(content: string): EditorView {
  wrapper = mount(CodeEditor, {
    props: { modelValue: content },
    global: { provide: { [appearanceKey as symbol]: appearance } },
    attachTo: document.body,
  });
  const editor = EditorView.findFromDOM(wrapper.get('.cm-editor').element as HTMLElement);
  if (!editor) throw new Error('未找到 CodeMirror 实例');
  return editor;
}

describe('源码编辑器个性化', () => {
  it('修改配色和字号后保留编辑器、内容、选区及撤销重做记录', async () => {
    const original = '# 标题\n\n原始内容';
    const editor = openEditor(original);
    const measure = vi.spyOn(editor, 'requestMeasure');
    const destroy = vi.spyOn(editor, 'destroy');
    const draft = '\n\n尚未保存的内容';
    editor.dispatch({ changes: { from: editor.state.doc.length, insert: draft } });
    editor.dispatch({ selection: { anchor: 5, head: 2 } });
    const selected = editor.state.selection.toJSON();

    appearance.setTheme('dark');
    appearance.setColor('accent', '#d5abfc');
    appearance.setFontSize('editorFontSize', 24);
    await nextTick();

    expect(EditorView.findFromDOM(wrapper!.get('.cm-editor').element as HTMLElement)).toBe(editor);
    expect(destroy).not.toHaveBeenCalled();
    expect(measure).toHaveBeenCalled();
    expect(editor.state.doc.toString()).toBe(original + draft);
    expect(editor.state.selection.toJSON()).toEqual(selected);
    expect(editor.state.facet(EditorView.darkTheme)).toBe(true);
    expect(wrapper!.emitted('update:modelValue')).toEqual([[original + draft]]);

    expect(undo(editor)).toBe(true);
    expect(editor.state.doc.toString()).toBe(original);
    expect(redo(editor)).toBe(true);
    expect(editor.state.doc.toString()).toBe(original + draft);
  });

  it('自定义背景决定明暗模式，恢复默认继续保留已编辑文本', async () => {
    appearance.setTheme('dark');
    const editor = openEditor('原始内容');
    editor.dispatch({ changes: { from: 4, insert: '与草稿' } });
    expect(editor.state.facet(EditorView.darkTheme)).toBe(true);

    appearance.setColor('background', '#ffffff');
    await nextTick();
    expect(editor.state.facet(EditorView.darkTheme)).toBe(false);

    appearance.setColor('background', '#101020');
    await nextTick();
    expect(editor.state.facet(EditorView.darkTheme)).toBe(true);

    appearance.reset();
    await nextTick();
    expect(editor.state.facet(EditorView.darkTheme)).toBe(false);
    expect(editor.state.doc.toString()).toBe('原始内容与草稿');
    expect(undo(editor)).toBe(true);
    expect(editor.state.doc.toString()).toBe('原始内容');
  });
});
