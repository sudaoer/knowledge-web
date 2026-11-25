<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue';
import { request } from '../api';
import Icon from '../editor/Icon.vue';
import ModelGraphView from './ModelGraph.vue';
import { nodeKinds, trainabilityLabels, type ModelCatalog, type ModelStructure } from './types';

const props = defineProps<{ modelId?: string }>();
const emit = defineEmits<{
  select: [id: string | undefined];
  navigate: [href: string, from: string];
}>();

interface GraphFrame { id: string; nodeId?: string }

const catalog = shallowRef<ModelCatalog>();
const model = shallowRef<ModelStructure>();
const loadingCatalog = ref(false);
const loadingModel = ref(false);
const catalogError = ref('');
const modelError = ref('');
const catalogRevision = ref(0);
const modelRevision = ref(0);
const graphTrail = ref<GraphFrame[]>([{ id: 'overview' }]);
const pageHeading = ref<HTMLHeadingElement>();
const graphHeading = ref<HTMLHeadingElement>();
const models = computed(() => catalog.value?.models ?? []);
const frame = computed(() => graphTrail.value[graphTrail.value.length - 1]!);
const graph = computed(() => model.value?.graphs.find(item => item.id === frame.value.id));
const selectedNode = computed(() => graph.value?.nodes.find(node => node.id === frame.value.nodeId));
const parameters = new Intl.NumberFormat('zh-CN');

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '读取失败，请重试。';
}

watch([() => !props.modelId, catalogRevision], async ([showCatalog, revision], [, previousRevision], onCleanup) => {
  if (!showCatalog && catalog.value && revision === previousRevision) return;
  const controller = new AbortController();
  onCleanup(() => controller.abort());
  loadingCatalog.value = true;
  catalogError.value = '';
  try {
    const result = await request<ModelCatalog>('/api/models', { signal: controller.signal });
    if (!controller.signal.aborted) catalog.value = result;
  } catch (error) {
    if (!controller.signal.aborted) catalogError.value = errorMessage(error);
  } finally {
    if (!controller.signal.aborted) loadingCatalog.value = false;
  }
}, { immediate: true });

watch([() => props.modelId, modelRevision], async ([id], _, onCleanup) => {
  model.value = undefined;
  modelError.value = '';
  graphTrail.value = [{ id: 'overview' }];
  loadingModel.value = Boolean(id);
  if (!id) return;

  const controller = new AbortController();
  onCleanup(() => controller.abort());
  try {
    const result = await request<ModelStructure>(`/api/models/${encodeURIComponent(id)}`, { signal: controller.signal });
    if (!controller.signal.aborted) model.value = result;
  } catch (error) {
    if (!controller.signal.aborted) modelError.value = errorMessage(error);
  } finally {
    if (!controller.signal.aborted) loadingModel.value = false;
  }
}, { immediate: true });

watch(() => Boolean(props.modelId), async () => {
  await nextTick();
  pageHeading.value?.focus({ preventScroll: true });
});

function selectModel(event: Event): void {
  emit('select', (event.currentTarget as HTMLSelectElement).value);
}

function selectNode(id?: string): void {
  frame.value.nodeId = id;
}

async function openDetail(id: string): Promise<void> {
  graphTrail.value.push({ id });
  await nextTick();
  graphHeading.value?.focus();
}

async function goBack(): Promise<void> {
  graphTrail.value.pop();
  await nextTick();
  graphHeading.value?.focus();
}
</script>

<template>
  <section class="model-browser scroll-view" aria-labelledby="model-page-title">
    <template v-if="!modelId">
      <header class="model-page-heading">
        <h1 ref="pageHeading" id="model-page-title" tabindex="-1">模型结构</h1>
        <button v-if="catalog" class="button compact" type="button" :disabled="loadingCatalog" @click="catalogRevision++">重新读取</button>
      </header>

      <p v-if="loadingCatalog && !catalog" class="model-status" role="status">正在读取模型目录…</p>
      <div v-if="catalogError" class="model-error" role="alert">
        <p>{{ catalogError }}</p>
        <button class="button compact" type="button" @click="catalogRevision++">重试</button>
      </div>
      <div v-if="models.length" class="model-catalog-grid">
        <button v-for="item in models" :key="item.id" class="model-catalog-card" type="button" @click="emit('select', item.id)">
          <Icon name="model" :size="22" />
          <strong>{{ item.title }}</strong>
          <small>{{ item.version }}</small>
          <span>{{ item.summary }}</span>
          <Icon class="model-card-arrow" name="arrow" :size="17" />
        </button>
      </div>
      <p v-else-if="!loadingCatalog && !catalogError" class="model-status">暂无可查看的模型结构。</p>
      <details v-if="catalog?.errors.length" class="model-file-errors" :open="!models.length">
        <summary>无法读取的结构文件（{{ catalog.errors.length }}）</summary>
        <ul>
          <li v-for="issue in catalog.errors" :key="issue.id"><code>{{ issue.id }}</code><span>{{ issue.message }}</span></li>
        </ul>
      </details>
    </template>

    <template v-else>
      <div class="model-navigation">
        <button class="text-button" type="button" @click="emit('select', undefined)">
          <Icon class="model-back-arrow" name="arrow" :size="15" />返回模型列表
        </button>
        <div class="model-switch">
          <label for="model-switch-select">切换模型</label>
          <select id="model-switch-select" :value="modelId" @change="selectModel">
            <option v-if="!models.some(item => item.id === modelId)" :value="modelId">{{ model?.title ?? modelId }}</option>
            <option v-for="item in models" :key="item.id" :value="item.id">{{ item.title }}</option>
          </select>
        </div>
      </div>
      <header class="model-detail-heading">
        <div class="model-page-heading">
          <h1 ref="pageHeading" id="model-page-title" tabindex="-1">{{ model?.title ?? '模型结构' }}</h1>
          <button v-if="model" class="button compact" type="button" @click="modelRevision++">重新读取</button>
        </div>
        <p v-if="model" class="model-summary">{{ model.summary }}</p>
      </header>
      <p v-if="loadingModel" class="model-status" role="status">正在读取模型结构…</p>
      <div v-if="modelError" class="model-error" role="alert">
        <p>{{ modelError }}</p>
        <button class="button compact" type="button" @click="modelRevision++">重试</button>
      </div>

      <template v-if="model && graph">
        <dl class="model-specs">
          <div><dt>版本</dt><dd>{{ model.version }}</dd></div>
          <div><dt>总参数</dt><dd>{{ parameters.format(model.parameters) }}</dd></div>
          <div v-if="model.trainable_parameters !== undefined"><dt>可训练参数</dt><dd>{{ parameters.format(model.trainable_parameters) }}</dd></div>
        </dl>

        <div class="model-graph-heading">
          <h2 ref="graphHeading" tabindex="-1">{{ graph.title }}</h2>
          <button v-if="graphTrail.length > 1" class="button compact" type="button" @click="goBack">
            <Icon class="model-back-arrow" name="arrow" :size="15" />返回上一级
          </button>
        </div>
        <div class="model-graph-workspace">
          <ModelGraphView :key="`${model.id}:${graph.id}`" :graph="graph" :initial-node-id="frame.nodeId" @select-node="selectNode" />
          <aside class="model-node-details" aria-label="节点详情" aria-live="polite">
            <h3>节点详情</h3>
            <template v-if="selectedNode">
              <h4>{{ selectedNode.label }}</h4>
              <dl class="model-node-specs">
                <div><dt>类型</dt><dd>{{ nodeKinds[selectedNode.kind] }}</dd></div>
                <div v-if="selectedNode.shape"><dt>张量形状</dt><dd><code>{{ selectedNode.shape }}</code></dd></div>
                <div v-if="selectedNode.parameter_count !== undefined"><dt>参数量</dt><dd>{{ parameters.format(selectedNode.parameter_count) }}</dd></div>
                <div v-if="selectedNode.trainability"><dt>训练状态</dt><dd>{{ trainabilityLabels[selectedNode.trainability] }}</dd></div>
              </dl>
              <p v-if="selectedNode.description">{{ selectedNode.description }}</p>
              <button v-if="selectedNode.detail_graph" class="button compact" type="button" @click="openDetail(selectedNode.detail_graph)">
                查看子图<Icon name="arrow" :size="15" />
              </button>
            </template>
            <p v-else>选择图中的节点查看详情。</p>
          </aside>
        </div>
        <section v-if="model.sources.length" class="model-sources" aria-labelledby="model-sources-title">
          <h2 id="model-sources-title">结构来源</h2>
          <ul>
            <li v-for="(source, index) in model.sources" :key="index">
              <a v-if="source.href" :href="source.href" @click.prevent="emit('navigate', source.href, `models/${model.id}.model.json`)">{{ source.label }}<Icon name="link" :size="13" /></a>
              <strong v-else>{{ source.label }}</strong>
              <code>{{ source.reference }}</code>
            </li>
          </ul>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.model-browser {
  min-width: 0;
  padding: clamp(22px, 3vw, 38px);
  padding-block-start: clamp(18px, 2.2vw, 30px);
  container-type: inline-size;
}
.model-page-heading, .model-graph-heading, .model-navigation {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.model-page-heading { margin: 0 0 22px; }
.model-page-heading h1 {
  color: var(--ink);
  font: 600 clamp(24px, 2.7vw, 32px)/1.38 var(--serif);
  overflow-wrap: anywhere;
  margin: 0;
}
.model-status, .model-error { padding: 14px 16px; border: 1px solid var(--line); border-radius: 7px; font-size: 13px; }
.model-status { background: var(--surface-alt); color: var(--muted); }
.model-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-bottom: 14px;
  background: var(--danger-bg);
  color: var(--danger);
}
.model-error p { margin: 0; overflow-wrap: anywhere; }
.model-error button { flex-shrink: 0; }
.model-catalog-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 215px), 1fr)); gap: 13px; }
.model-catalog-card {
  position: relative;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  padding: 19px 19px 26px;
  text-align: left;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: 9px;
  overflow-wrap: anywhere;
}
.model-catalog-card:hover { background: var(--soft); border-color: var(--accent); }
.model-catalog-card > svg { color: var(--accent); }
.model-catalog-card strong { font-size: 15px; line-height: 1.5; }
.model-catalog-card small, .model-catalog-card span { color: var(--muted); font-size: 12px; line-height: 1.6; }
.model-catalog-card span { padding-right: 8px; }
.model-card-arrow { position: absolute; bottom: 10px; right: 14px; }
.model-file-errors {
  margin-top: 15px;
  padding: 12px 14px;
  background: var(--warning-bg);
  border-radius: 7px;
  color: var(--warning);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.model-file-errors summary { cursor: pointer; }
.model-file-errors li { margin: 6px 0; }
.model-file-errors li span { margin-inline-start: 8px; }
.model-navigation { margin-bottom: 12px; }
.model-navigation .text-button { font-size: 12px; }
.model-back-arrow { transform: rotate(180deg); }
.model-switch { display: flex; align-items: center; gap: 9px; max-width: 100%; font-size: 12px; }
.model-switch label { flex-shrink: 0; color: var(--muted); }
.model-switch select {
  min-width: 0;
  max-width: min(285px, 68vw);
  min-height: 33px;
  padding: 5px 8px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  color: var(--ink);
  text-overflow: ellipsis;
}
.model-detail-heading { margin-bottom: 14px; }
.model-detail-heading .model-page-heading { margin: 0; flex-wrap: nowrap; }
.model-detail-heading .button { flex-shrink: 0; }
.model-summary { color: var(--muted); font-size: 13px; line-height: 1.7; margin: 7px 0 0; }
.model-specs { display: flex; flex-wrap: wrap; gap: 6px 19px; margin: 0 0 21px; font-size: 12px; }
.model-specs > div { display: flex; gap: 6px; align-items: baseline; min-width: 0; }
.model-specs dt, .model-node-specs dt { color: var(--muted); flex-shrink: 0; }
.model-specs dd, .model-node-specs dd { margin: 0; overflow-wrap: anywhere; }
.model-graph-heading { margin-bottom: 9px; min-height: 33px; }
.model-graph-heading h2, .model-sources h2 { font-size: 16px; line-height: 1.45; margin: 0; }
.model-graph-workspace {
  display: grid;
  align-items: start;
  grid-template-columns: minmax(0, 1fr) minmax(188px, 24%);
  gap: 13px;
}
.model-node-details {
  min-width: 0;
  padding: 15px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--surface-alt);
  overflow-wrap: anywhere;
  font-size: 12px;
}
.model-node-details h3 { margin: 0 0 12px; color: var(--muted); font-size: 12px; font-weight: 500; }
.model-node-details h4 { margin: 0 0 10px; color: var(--ink); font-size: 16px; }
.model-node-details p { color: var(--muted); margin: 0; line-height: 1.7; }
.model-node-details .button { margin-top: 12px; }
.model-node-specs { display: grid; gap: 7px; margin: 0 0 12px; }
.model-node-specs div { display: flex; flex-wrap: wrap; gap: 4px 7px; align-items: baseline; }
.model-sources { margin-top: 25px; }
.model-sources ul { list-style: none; padding: 0; margin: 10px 0 0; }
.model-sources li { display: grid; gap: 4px; padding: 10px 0; border-top: 1px solid var(--line); overflow-wrap: anywhere; }
.model-sources a, .model-sources strong { justify-self: start; font-size: 13px; font-weight: 600; }
.model-sources a svg { margin-left: 5px; }
.model-sources code { color: var(--muted); font-size: 11px; line-height: 1.6; }
@container (max-width: 590px) {
  .model-graph-workspace { grid-template-columns: minmax(0, 1fr); }
}
</style>
