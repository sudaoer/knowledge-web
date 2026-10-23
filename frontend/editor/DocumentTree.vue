<script setup lang="ts">
import { computed } from 'vue';
import type { DocumentItem } from '../api';
import Icon from './Icon.vue';

const props = withDefaults(defineProps<{ documents: DocumentItem[]; selected?: string; prefix?: string }>(), { selected: '', prefix: '' });
const emit = defineEmits<{ select: [path: string] }>();
const labels: Record<string, string> = { knowledge: '知识条目', notes: '阅读笔记', papers: '论文笔记', projects: '项目记录', inbox: '待整理', templates: '写作模板', concepts: '概念', syntheses: '综合', maps: '主题地图' };
const files = computed(() => props.documents.filter(item => !item.path.slice(props.prefix.length).includes('/')));
const folders = computed(() => [...new Set(props.documents.map(item => item.path.slice(props.prefix.length)).filter(path => path.includes('/')).map(path => path.split('/')[0]!))].sort());
function members(folder: string): DocumentItem[] { return props.documents.filter(item => item.path.startsWith(`${props.prefix}${folder}/`)); }
function displayName(item: DocumentItem): string { return item.title || item.path.split('/').at(-1) || item.path; }
</script>

<template>
  <div class="document-tree">
    <button v-for="item in files" :key="item.path" class="tree-file" :class="{ selected: selected === item.path }" :title="item.path" @click="emit('select', item.path)">
      <Icon name="file" :size="16" /><span>{{ displayName(item) }}</span><Icon v-if="item.readonly" name="lock" :size="12" />
    </button>
    <details v-for="folder in folders" :key="folder" class="tree-folder" :open="!prefix || selected.startsWith(`${prefix}${folder}/`)">
      <summary><Icon name="chevron" :size="13" /><Icon name="folder" :size="16" /><span>{{ labels[folder] ?? folder }}</span><small>{{ members(folder).length }}</small></summary>
      <DocumentTree :documents="members(folder)" :selected="selected" :prefix="`${prefix}${folder}/`" @select="emit('select', $event)" />
    </details>
  </div>
</template>
