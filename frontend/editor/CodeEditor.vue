<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { EditorState } from '@codemirror/state';
import { EditorView, keymap } from '@codemirror/view';
import { basicSetup } from 'codemirror';
import { markdown } from '@codemirror/lang-markdown';

const props = withDefaults(defineProps<{ modelValue: string; readonly?: boolean; label?: string }>(), { readonly: false, label: 'Markdown 源码' });
const emit = defineEmits<{ 'update:modelValue': [value: string]; save: [] }>();
const host = ref<HTMLDivElement>();
let view: EditorView | undefined;
let replacing = false;

function mountEditor(): void {
  if (!host.value) return;
  view?.destroy();
  view = new EditorView({
    parent: host.value,
    state: EditorState.create({ doc: props.modelValue, extensions: [
      basicSetup,
      markdown(),
      EditorView.lineWrapping,
      EditorState.readOnly.of(props.readonly),
      EditorView.contentAttributes.of({ 'aria-label': props.label, spellcheck: 'false' }),
      keymap.of([{ key: 'Mod-s', preventDefault: true, run: () => { emit('save'); return true; } }]),
      EditorView.updateListener.of(update => {
        if (update.docChanged && !replacing) emit('update:modelValue', update.state.doc.toString());
      }),
      EditorView.theme({
        '&': { height: '100%', fontSize: '13px', background: '#faf9f5' },
        '.cm-scroller': { overflow: 'auto', fontFamily: '"IBM Plex Mono", "SFMono-Regular", Consolas, monospace', lineHeight: '1.8' },
        '.cm-content': { padding: '24px 14px' },
        '.cm-gutters': { background: '#f5f4ee', color: '#a2a69d', borderRight: '1px solid #e4e6de' },
        '.cm-activeLine': { background: '#edefe7' },
        '.cm-activeLineGutter': { background: '#e8ece2' },
        '&.cm-focused': { outline: 'none' },
        '.cm-cursor': { borderLeftColor: '#285746' },
        '.cm-selectionBackground, &.cm-focused .cm-selectionBackground': { background: '#d9e6d8' },
      }),
    ] }),
  });
}

onMounted(mountEditor);
watch(() => props.readonly, mountEditor);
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
