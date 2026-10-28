<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { Compartment, EditorState } from '@codemirror/state';
import { EditorView, keymap } from '@codemirror/view';
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language';
import { tags } from '@lezer/highlight';
import { basicSetup } from 'codemirror';
import { markdown } from '@codemirror/lang-markdown';
import { getColorScheme, useAppearance } from '../appearance';

const props = withDefaults(defineProps<{ modelValue: string; readonly?: boolean; label?: string }>(), { readonly: false, label: 'Markdown 源码' });
const emit = defineEmits<{ 'update:modelValue': [value: string]; save: [] }>();
const { settings } = useAppearance();
const host = ref<HTMLDivElement>();
const appearance = new Compartment();
let view: EditorView | undefined;
let replacing = false;

const highlighting = HighlightStyle.define([
  { tag: tags.heading, color: 'var(--accent)', fontWeight: 'bold', textDecoration: 'underline' },
  { tag: tags.strong, fontWeight: 'bold' },
  { tag: tags.emphasis, fontStyle: 'italic' },
  { tag: tags.strikethrough, textDecoration: 'line-through' },
  { tag: [tags.link, tags.url], color: 'var(--accent-hover)', textDecoration: 'underline' },
  { tag: [tags.keyword, tags.operatorKeyword, tags.tagName], color: 'var(--accent)' },
  { tag: [tags.string, tags.regexp, tags.inserted], color: 'color-mix(in srgb, var(--accent) 65%, var(--ink))' },
  { tag: [tags.number, tags.bool, tags.null, tags.atom, tags.typeName], color: 'color-mix(in srgb, var(--accent) 35%, var(--ink))' },
  { tag: [tags.comment, tags.meta, tags.quote], color: 'var(--muted)' },
  { tag: tags.monospace, fontFamily: '"IBM Plex Mono", "SFMono-Regular", Consolas, monospace' },
  { tag: [tags.invalid, tags.deleted], color: 'var(--ink)', textDecoration: 'underline wavy' },
]);

function editorTheme() {
  return EditorView.theme({
    '&': { height: '100%', color: 'var(--ink)', fontSize: 'var(--editor-font-size)', background: 'var(--surface)' },
    '.cm-scroller': { overflow: 'auto', fontFamily: '"IBM Plex Mono", "SFMono-Regular", Consolas, monospace', lineHeight: '1.8' },
    '.cm-content': { padding: '24px 14px', caretColor: 'var(--accent)' },
    '.cm-gutters': { background: 'var(--surface-alt)', color: 'var(--faint)', borderRight: '1px solid var(--line)' },
    '.cm-activeLine': { background: 'var(--hover)' },
    '.cm-activeLineGutter': { background: 'var(--selected)' },
    '&.cm-focused': { outline: 'none' },
    '.cm-cursor, .cm-dropCursor': { borderLeftColor: 'var(--accent)' },
    '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': { background: 'var(--selection)' },
    '&.cm-focused .cm-matchingBracket, &.cm-focused .cm-nonmatchingBracket': { background: 'var(--selected)', color: 'var(--ink)' },
    '.cm-panels, .cm-tooltip': { fontSize: '13px', background: 'var(--surface-alt)', color: 'var(--ink)', borderColor: 'var(--line)' },
    '.cm-tooltip-autocomplete ul li[aria-selected]': { background: 'var(--selected)', color: 'var(--ink)' },
    '.cm-button': { background: 'var(--soft)', color: 'var(--ink)', border: '1px solid var(--line)' },
    '.cm-textfield': { background: 'var(--surface)', color: 'var(--ink)', border: '1px solid var(--line)' },
    '.cm-searchMatch': { background: 'var(--selection)', outline: '1px solid var(--accent)' },
    '.cm-searchMatch.cm-searchMatch-selected': { background: 'var(--selected)' },
    '.cm-selectionMatch': { background: 'var(--selection)' },
    '.cm-foldPlaceholder': { background: 'var(--soft)', color: 'var(--muted)', borderColor: 'var(--line)' },
  }, { dark: getColorScheme(settings.value.background) === 'dark' });
}

function mountEditor(): void {
  if (!host.value) return;
  view?.destroy();
  view = new EditorView({
    parent: host.value,
    state: EditorState.create({ doc: props.modelValue, extensions: [
      basicSetup,
      markdown(),
      syntaxHighlighting(highlighting),
      EditorView.lineWrapping,
      EditorState.readOnly.of(props.readonly),
      EditorView.contentAttributes.of({ 'aria-label': props.label, spellcheck: 'false' }),
      keymap.of([{ key: 'Mod-s', preventDefault: true, run: () => { emit('save'); return true; } }]),
      EditorView.updateListener.of(update => {
        if (update.docChanged && !replacing) emit('update:modelValue', update.state.doc.toString());
      }),
      appearance.of(editorTheme()),
    ] }),
  });
}

onMounted(mountEditor);
watch(() => props.readonly, mountEditor);
watch([() => settings.value.background, () => settings.value.editorFontSize], ([background, fontSize], [previousBackground, previousFontSize]) => {
  if (!view) return;
  if (background !== previousBackground) view.dispatch({ effects: appearance.reconfigure(editorTheme()) });
  if (fontSize !== previousFontSize) view.requestMeasure();
}, { flush: 'post' });
watch(() => props.modelValue, value => {
  if (view && value !== view.state.doc.toString()) {
    replacing = true;
    view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: value } });
    replacing = false;
  }
});
onBeforeUnmount(() => view?.destroy());
</script>

<template><div ref="host" class="code-editor" /></template>
