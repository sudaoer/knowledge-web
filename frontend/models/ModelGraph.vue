<script setup lang="ts">
import { computed, onBeforeUnmount, shallowRef, ref, watch } from 'vue';
import {
  Background, BaseEdge, Handle, Position, VueFlow, getViewportForBounds,
  type AriaLabelConfig, type VueFlowInstance,
} from '@xyflow/vue';
import '@xyflow/vue/base.css';
import Icon from '../editor/Icon.vue';
import { layoutModelGraph, type ModelFlowEdge, type ModelFlowLayout, type ModelFlowNode, type ModelFlowNodeData } from './layout';
import { nodeKinds, trainabilityLabels, type ModelStructure } from './types';

const props = defineProps<{ model: ModelStructure }>();
const emit = defineEmits<{ selectNode: [node: ModelFlowNode | undefined] }>();
const layout = shallowRef<ModelFlowLayout>();
const expanded = shallowRef<ReadonlySet<string>>(new Set());
const selectedId = ref<string>();
const loading = ref(false);
const layoutFailed = ref(false);
const nodes = computed(() => layout.value?.nodes ?? []);
const edges = computed(() => layout.value?.edges ?? []);
const activeFlow = shallowRef<VueFlowInstance<ModelFlowNode, ModelFlowEdge>>();
const canvas = ref<HTMLDivElement>();
const zoom = ref(1);
const minZoom = 0.005;
const maxZoom = 2.5;
const ariaLabels: Partial<AriaLabelConfig> = {
  'edge.a11yDescription.default': '实线连接数据端口，虚线连接权重和缓冲区。',
  'handle.ariaLabel': '连线端点',
};
let layoutRequest = 0;
let firstLayout = true;

function fitCanvas(): void {
  const flow = activeFlow.value;
  const size = canvas.value?.getBoundingClientRect();
  const bounds = layout.value?.bounds;
  if (!flow || !bounds || !size?.width || !size.height) return;
  firstLayout = false;
  void flow.setViewport(getViewportForBounds(bounds, size.width, size.height, minZoom, 1.25, '22px'));
}

function initializeFlow(flow: VueFlowInstance<ModelFlowNode, ModelFlowEdge>): void {
  activeFlow.value = flow;
  if (firstLayout) fitCanvas();
}

function publishSelection(): void {
  emit('selectNode', nodes.value.find(node => node.id === selectedId.value));
}

async function redraw(anchorId?: string): Promise<void> {
  const request = ++layoutRequest;
  loading.value = true;
  layoutFailed.value = false;
  try {
    const next = await layoutModelGraph(props.model, expanded.value, selectedId.value);
    if (request !== layoutRequest) return;
    const from = anchorId ? layout.value?.positions.get(anchorId) : undefined;
    const to = anchorId ? next.positions.get(anchorId) : undefined;
    const flow = activeFlow.value;
    layout.value = next;
    publishSelection();
    if (firstLayout) fitCanvas();
    else if (flow && from && to) {
      const viewport = flow.getViewport();
      void flow.setViewport({
        x: viewport.x + (from.x - to.x) * viewport.zoom,
        y: viewport.y + (from.y - to.y) * viewport.zoom,
        zoom: viewport.zoom,
      });
    }
  } catch {
    if (request === layoutRequest) layoutFailed.value = true;
  } finally {
    if (request === layoutRequest) loading.value = false;
  }
}

function selectNode(id?: string): void {
  if (selectedId.value === id) return;
  const anchor = id ?? selectedId.value;
  selectedId.value = id;
  publishSelection();
  void redraw(anchor);
}

function toggleNode(id: string): void {
  const next = new Set(expanded.value);
  if (next.has(id)) {
    next.delete(id);
    if (selectedId.value?.startsWith(`${id}/`)) {
      selectedId.value = id;
      publishSelection();
    }
  } else {
    next.add(id);
  }
  expanded.value = next;
  void redraw(id);
}

function keepFocusedControlVisible(event: FocusEvent): void {
  const control = event.currentTarget;
  const flow = activeFlow.value;
  if (!(control instanceof HTMLElement) || !control.matches(':focus-visible') || !canvas.value || !flow) return;
  const area = canvas.value.getBoundingClientRect();
  const button = control.getBoundingClientRect();
  const x = Math.max(area.left + 12 - button.left, 0) + Math.min(area.right - 12 - button.right, 0);
  const y = Math.max(area.top + 12 - button.top, 0) + Math.min(area.bottom - 12 - button.bottom, 0);
  if (x === 0 && y === 0) return;
  const viewport = flow.getViewport();
  void flow.setViewport({ x: viewport.x + x, y: viewport.y + y, zoom: viewport.zoom });
}

function panCanvas(event: KeyboardEvent): void {
  const flow = activeFlow.value;
  if (!flow) return;
  const offsets: Record<string, [number, number]> = {
    ArrowLeft: [48, 0],
    ArrowRight: [-48, 0],
    ArrowUp: [0, 48],
    ArrowDown: [0, -48],
  };
  const offset = offsets[event.key];
  if (!offset) return;
  event.preventDefault();
  const viewport = flow.getViewport();
  void flow.setViewport({ x: viewport.x + offset[0], y: viewport.y + offset[1], zoom: viewport.zoom });
}

function visibleShapes(data: ModelFlowNodeData) {
  return data.model?.kind === 'output' && data.inputShapes?.length ? data.inputShapes : data.outputShapes ?? [];
}

watch(() => props.model, () => {
  expanded.value = new Set();
  selectedId.value = undefined;
  layout.value = undefined;
  firstLayout = true;
  publishSelection();
  void redraw();
}, { immediate: true });
onBeforeUnmount(() => { layoutRequest++; });
defineExpose({ toggleNode });
</script>

<template>
  <section class="model-graph-panel" aria-label="模型结构图">
    <div class="model-graph-toolbar">
      <div class="model-graph-legend" aria-label="连线图例">
        <span>数据流</span>
        <span class="model-weight-legend">权重和缓冲区</span>
      </div>
      <div class="model-graph-controls" role="group" aria-label="画布缩放">
        <button class="button compact" type="button" aria-label="缩小" title="缩小" :disabled="!activeFlow || zoom <= minZoom" @click="activeFlow?.zoomOut()">−</button>
        <span class="model-zoom">{{ Math.round(zoom * 100) }}%</span>
        <button class="button compact" type="button" aria-label="放大" title="放大" :disabled="!activeFlow || zoom >= maxZoom" @click="activeFlow?.zoomIn()">+</button>
        <button class="button compact" type="button" :disabled="!activeFlow || !layout" @click="fitCanvas">适应画布</button>
      </div>
    </div>
    <div
      ref="canvas"
      class="model-canvas"
      role="region"
      aria-label="模型结构画布，可拖动或按方向键移动"
      :aria-busy="loading"
      tabindex="0"
      @keydown.self="panCanvas"
      @keydown.esc="selectNode()"
    >
      <VueFlow
        :nodes="nodes"
        :edges="edges"
        class="model-flow"
        :min-zoom="minZoom"
        :max-zoom="maxZoom"
        :nodes-draggable="false"
        :nodes-connectable="false"
        :nodes-focusable="false"
        :elements-selectable="false"
        :elevate-nodes-on-select="false"
        :edges-focusable="false"
        :edges-reconnectable="false"
        z-index-mode="manual"
        :delete-key-code="null"
        :selection-key-code="null"
        :multi-selection-key-code="null"
        :pan-activation-key-code="null"
        :zoom-on-double-click="false"
        :default-marker-color="'var(--model-edge)'"
        :aria-label-config="ariaLabels"
        @init="initializeFlow"
        @pane-click="selectNode()"
        @viewport-change="zoom = $event.zoom"
      >
        <Background color="var(--line)" :gap="23" :size="1" />
        <template #node-model="{ id, data }">
          <template v-if="data">
            <Handle type="target" :position="Position.Top" :connectable="false" />
            <div
              v-if="data.model"
              class="model-node"
              :class="[data.model.kind, data.model.trainability, { selected: selectedId === id, 'model-node-group': data.expanded }]"
              :data-model-node-id="id"
            >
              <div class="model-node-title nopan">
                <button
                  class="model-node-select"
                  type="button"
                  :aria-label="data.model.label"
                  :aria-pressed="selectedId === id"
                  @focus="keepFocusedControlVisible"
                  @click.stop="selectNode(id)"
                >
                  <strong>{{ data.model.label }}</strong>
                  <template v-if="!data.expanded">
                    <span v-for="port in visibleShapes(data)" :key="port.id" class="model-node-shape">
                      <span v-if="port.label || visibleShapes(data).length > 1">{{ port.label ?? port.id }}</span>
                      <code :title="port.shape">{{ port.shape }}</code>
                    </span>
                    <span v-if="!visibleShapes(data).length" class="model-node-kind">
                      {{ data.model.trainability ? trainabilityLabels[data.model.trainability] : nodeKinds[data.model.kind] }}
                    </span>
                  </template>
                </button>
                <button
                  v-if="data.model.detail_graph"
                  class="model-expand-toggle"
                  type="button"
                  :aria-label="`${data.expanded ? '折叠' : '展开'} ${data.model.label}`"
                  :aria-expanded="Boolean(data.expanded)"
                  @focus="keepFocusedControlVisible"
                  @click.stop="toggleNode(id)"
                >
                  <Icon name="chevron" :size="15" />
                </button>
              </div>
            </div>
            <div v-else-if="data.weight" class="model-weight-node" :data-model-weight-key="data.weight.state_key" :title="data.weight.state_key">
              <strong>{{ data.weight.symbol }}</strong>
              <code>[{{ data.weight.shape.join(',') }}]</code>
            </div>
            <Handle type="source" :position="Position.Bottom" :connectable="false" />
          </template>
        </template>
        <template #edge-data-flow="{ source, target, data, label, markerEnd }">
          <BaseEdge
            v-if="data"
            :class="data.weight ? 'model-weight-edge' : 'model-data-edge'"
            :data-model-edge-source="source"
            :data-model-edge-target="target"
            :data-model-edge-source-port="data.sourcePort"
            :data-model-edge-target-port="data.targetPort"
            :path="data.path"
            :label="label"
            :label-x="data.labelX"
            :label-y="data.labelY"
            :marker-end="markerEnd"
            :interaction-width="0"
            :label-style="{ fill: data.weight ? 'var(--warning)' : 'var(--muted)', fontSize: '12px' }"
            :label-bg-style="{ fill: 'var(--surface-alt)' }"
          />
        </template>
      </VueFlow>
      <p v-if="loading && !layout" class="model-layout-status" role="status">正在布置模型结构…</p>
      <div v-if="layoutFailed" class="model-layout-status" role="alert">
        <span>无法布置模型结构。</span>
        <button type="button" class="button compact" @click="redraw(selectedId)">重试布局</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.model-graph-panel {
  min-width: 0;
  overflow: hidden;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 10px;
}
.model-graph-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  flex-wrap: wrap;
  padding: 7px 10px 7px 13px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 11px;
}
.model-graph-controls { display: flex; align-items: center; gap: 5px; }
.model-graph-controls .button { white-space: nowrap; }
.model-graph-controls .button:focus-visible { outline-offset: 0; }
.model-graph-controls .button[aria-label] { min-width: 32px; padding-inline: 6px; font-size: 15px; }
.model-graph-legend { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.model-graph-legend span { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.model-graph-legend span::before { content: ''; width: 14px; border-top: 1.5px solid var(--accent); }
.model-graph-legend .model-weight-legend::before { border-color: var(--warning); border-top-style: dashed; }
.model-zoom { min-width: 3.5em; text-align: center; font-variant-numeric: tabular-nums; }
.model-canvas {
  height: clamp(350px, calc(100dvh - 355px), 640px);
  position: relative;
  background: var(--surface-alt);
}
.model-canvas:focus-visible { outline: 2px solid var(--focus); outline-offset: -3px; }
.model-flow {
  --model-edge: color-mix(in srgb, var(--accent) 67%, var(--surface));
  --model-weight-edge: var(--warning);
  --xy-edge-stroke: var(--model-edge);
  --xy-edge-stroke-width: 1.45;
  --xy-attribution-background-color: var(--surface);
}
.model-flow :deep(.vue-flow__edge-path) { stroke-linejoin: round; }
.model-flow :deep(.model-weight-edge) { stroke: var(--model-weight-edge); stroke-dasharray: 5 4; }
.model-flow :deep(.vue-flow__handle) { visibility: hidden; }
.model-layout-status {
  position: absolute;
  inset: 12px auto auto 12px;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  color: var(--muted);
  font-size: 12px;
}
.model-node {
  width: 100%;
  height: 100%;
  display: grid;
  align-items: center;
  padding: 5px 7px;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: var(--surface);
  color: var(--ink);
  pointer-events: none;
}
.model-node.input { background: var(--surface-alt); border-style: dashed; border-color: var(--faint); }
.model-node.output { background: var(--soft); border-color: var(--accent); }
.model-node.frozen { border-left: 3px solid var(--faint); }
.model-node.trainable { border-left: 3px solid var(--accent); }
.model-node.selected, .model-node:has(button:hover) {
  border-color: var(--accent);
  background: var(--hover);
}
.model-node.selected { box-shadow: inset 0 0 0 1px var(--accent); }
.model-node:has(.model-expand-toggle) { align-items: start; }
.model-node-group {
  padding: 6px 8px;
  background: color-mix(in srgb, var(--accent) 4%, var(--surface));
  border-color: color-mix(in srgb, var(--accent) 45%, var(--line));
}
.model-node-group.selected, .model-node-group:has(button:hover) {
  background: color-mix(in srgb, var(--accent) 5%, var(--surface));
}
.model-node-title { display: flex; align-items: start; gap: 4px; min-width: 0; }
.model-node-group .model-node-title { max-width: 174px; }
.model-node-title button { pointer-events: auto; }
.model-node-select { flex: 1; min-width: 0; padding: 3px 2px; text-align: left; display: grid; gap: 2px; }
.model-node-title strong { font-size: 14px; line-height: 1.2; font-weight: 600; overflow-wrap: anywhere; }
.model-node-shape { display: flex; flex-wrap: nowrap; align-items: baseline; gap: 5px; min-width: 0; white-space: nowrap; }
.model-node-shape, .model-node-kind, .model-weight-node code { font-size: 11px; line-height: 1.2; color: var(--muted); }
.model-node-shape code { overflow: hidden; text-overflow: ellipsis; }
.model-expand-toggle {
  display: grid;
  place-items: center;
  flex: 0 0 28px;
  height: 28px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--surface);
  color: var(--accent);
}
.model-expand-toggle:hover { background: var(--hover); }
.model-expand-toggle[aria-expanded="true"] svg { transform: rotate(90deg); }
.model-weight-node {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 3px;
  width: 100%;
  height: 100%;
  padding: 5px 9px;
  border: 1px dashed var(--warning);
  border-radius: 5px;
  background: var(--warning-bg);
  color: var(--warning);
  font-size: 12px;
  pointer-events: auto;
}
</style>
