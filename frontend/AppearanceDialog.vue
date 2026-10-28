<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { fontLimits, presets, useAppearance, type ColorKey, type FontSizeKey, type PresetTheme } from './appearance';
import Icon from './editor/Icon.vue';

const emit = defineEmits<{ close: [] }>();
const appearance = useAppearance();
const { settings, storageError } = appearance;
const dialog = ref<HTMLDialogElement>();
const colors: { key: ColorKey; label: string }[] = [
  { key: 'background', label: '背景色' }, { key: 'foreground', label: '文字色' }, { key: 'accent', label: '强调色' },
];
const fonts: { key: FontSizeKey; label: string; hint: string }[] = [
  { key: 'readingFontSize', label: '阅读字号', hint: '知识正文、实时预览与论文正文' },
  { key: 'editorFontSize', label: '源码字号', hint: 'Markdown 源码与合并编辑器' },
];
onMounted(() => dialog.value?.showModal());
function close(): void { dialog.value?.close(); }
function backdropClick(event: MouseEvent): void {
  if (event.target !== dialog.value) return;
  const box = dialog.value.getBoundingClientRect();
  if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) close();
}
function changeColor(key: ColorKey, event: Event): void {
  const input = event.target as HTMLInputElement;
  appearance.setColor(key, input.value);
}
function changeSize(key: FontSizeKey, event: Event): void {
  appearance.setFontSize(key, (event.target as HTMLInputElement).valueAsNumber);
}
</script>

<template>
  <dialog ref="dialog" class="dialog appearance-dialog" aria-labelledby="appearance-title" @close="emit('close')" @click="backdropClick" @keydown.esc.stop>
    <div class="dialog-header"><h2 id="appearance-title">个性化设置</h2><button class="icon-button" aria-label="关闭个性化设置" @click="close"><Icon name="close" /></button></div>
    <p class="dialog-description">调整后立即生效，保存在当前浏览器。</p>
    <fieldset class="appearance-section"><legend>配色 <span v-if="settings.theme === 'custom'">· 自定义</span></legend>
      <div class="theme-presets"><button v-for="(preset, key) in presets" :key="key" class="theme-preset" :aria-pressed="settings.theme === key" @click="appearance.setTheme(key as PresetTheme)"><span class="theme-swatch" aria-hidden="true" :style="{ background: preset.background, color: preset.foreground, borderColor: preset.accent }">Aa</span>{{ preset.name }}</button></div>
      <div v-for="color in colors" :key="color.key" class="appearance-color">
        <label :for="`appearance-${color.key}`">{{ color.label }}</label>
        <input :id="`appearance-${color.key}`" type="color" :value="settings[color.key]" @input="changeColor(color.key, $event)" />
        <input type="text" :aria-label="`${color.label}十六进制`" :value="settings[color.key]" pattern="#[0-9a-fA-F]{6}" required maxlength="7" title="六位十六进制颜色，例如 #315b46" spellcheck="false" @input="changeColor(color.key, $event)" @blur="($event.target as HTMLInputElement).value = settings[color.key]" />
      </div>
    </fieldset>
    <fieldset class="appearance-section"><legend>字体大小</legend>
      <div v-for="font in fonts" :key="font.key" class="appearance-font">
        <label :for="`appearance-${font.key}`">{{ font.label }}<small>{{ font.hint }}</small></label>
        <div class="font-controls"><input type="range" :aria-label="`${font.label}滑块`" :min="fontLimits[font.key].min" :max="fontLimits[font.key].max" step="1" :value="settings[font.key]" @input="changeSize(font.key, $event)" /><input :id="`appearance-${font.key}`" type="number" :aria-label="font.label" :min="fontLimits[font.key].min" :max="fontLimits[font.key].max" step="1" :value="settings[font.key]" @input="changeSize(font.key, $event)" @blur="($event.target as HTMLInputElement).value = String(settings[font.key])" /><span>px</span></div>
      </div>
    </fieldset>
    <p v-if="storageError" class="form-error" role="status">{{ storageError }}</p>
    <div class="dialog-actions"><button class="button" @click="appearance.reset">恢复默认</button><button class="button primary" @click="close">完成</button></div>
  </dialog>
</template>

<style scoped>
.appearance-dialog { width: 480px; padding: 26px 30px; color: var(--ink); }
.dialog-header { margin-bottom: 6px; }.dialog-header h2 { margin: 0; }
.appearance-dialog::backdrop { background: var(--overlay); backdrop-filter: blur(3px); }
.appearance-section { border: 0; padding: 0; margin: 22px 0 0; min-width: 0; }
.appearance-section legend { font-size: 13px; font-weight: 600; padding: 0; margin-bottom: 14px; }
.appearance-section legend span { color: var(--muted); font-weight: 400; }
.theme-presets { display: flex; gap: 10px; margin-bottom: 19px; }
.theme-preset { flex: 1; display: flex; align-items: center; gap: 8px; padding: 8px; border: 1px solid var(--line); border-radius: 6px; font-size: 12px; }
.theme-preset[aria-pressed="true"] { outline: 2px solid var(--accent); outline-offset: 1px; background: var(--soft); }
.theme-swatch { border: 2px solid; border-radius: 4px; padding: 4px; font-family: Georgia, serif; }
.appearance-color { display: grid; grid-template-columns: 1fr 40px 105px; align-items: center; gap: 12px; margin-top: 10px; font-size: 12px; }
input { color: var(--ink); background: var(--surface-alt); border: 1px solid var(--line); border-radius: 4px; min-width: 0; }
input[type="color"] { width: 40px; height: 32px; padding: 2px; cursor: pointer; }
input[type="text"] { width: 100%; padding: 7px; font-family: Consolas, monospace; font-size: 12px; }
input:invalid { border-color: var(--danger); }
.appearance-font { margin: 15px 0; font-size: 12px; }
.appearance-font label { display: block; }.appearance-font small { display: block; margin-top: 5px; color: var(--muted); font-size: 11px; }
.font-controls { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
input[type="range"] { flex: 1; width: 100%; accent-color: var(--accent); }
input[type="number"] { width: 63px; padding: 6px; font-size: 12px; }
.font-controls span { color: var(--muted); }.dialog-actions { margin-top: 18px; padding-top: 18px; }
</style>
