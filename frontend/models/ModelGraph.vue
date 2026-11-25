<script setup lang="ts">
import { onBeforeUnmount, onMounted, shallowRef, ref } from 'vue';
import {
  Background, BaseEdge, Handle, Position, VueFlow, getViewportForBounds,
  type AriaLabelConfig, type SelectionChangeEvent, type VueFlowInstance,
} from '@xyflow/vue';
import '@xyflow/vue/base.css';
import Icon from '../editor/Icon.vue';
import { layoutModelGraph, type ModelFlowEdge, type ModelFlowNode } from './layout';
import { nodeKinds, trainabilityLabels, type ModelGraph } from './types';

const props = defineProps<{ graph: ModelGraph; initialNodeId?: string }>();
const emit = defineEmits<{ selectNode: [id: string | undefined] }>();
const layout = layoutModelGraph(props.graph, props.initialNodeId);
const nodes = shallowRef(layout.nodes);
const edges = shallowRef(layout.edges);
const activeFlow = shallowRef<VueFlowInstance<ModelFlowNode, ModelFlowEdge>>();
const canvas = ref<HTMLDivElement>();
const zoom = ref(1);
const minZoom = 0.08;
const maxZoom = 2.5;
const nodeKeyboardHint = '按回车或空格选择模型节点，按退出键取消。';
const ariaLabels: Partial<AriaLabelConfig> = {
  'node.a11yDescription.default': nodeKeyboardHint,
  'node.a11yDescription.keyboardDisabled': nodeKeyboardHint,
  'edge.a11yDescription.default': '连线表示两个模型节点之间的数据流。',
  'handle.ariaLabel': '连线端点',
};
let resizeObserver: ResizeObserver | undefined;

function fitCanvas(): void {
  const flow = activeFlow.value;
  const size = canvas.value?.getBoundingClientRect();
  if (!flow || !size?.width || !size.height) return;
  void flow.setViewport(getViewportForBounds(layout.bounds, size.width, size.height, minZoom, 1.25, '22px'));
}

function initializeFlow(flow: VueFlowInstance<ModelFlowNode, ModelFlowEdge>): void {
  activeFlow.value = flow;
  fitCanvas();
}

function selectNode(selection: SelectionChangeEvent<ModelFlowNode, ModelFlowEdge>): void {
  emit('selectNode', selection.nodes[0]?.id);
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

onMounted(() => {
  if (!canvas.value || typeof ResizeObserver === 'undefined') return;
  resizeObserver = new ResizeObserver(fitCanvas);
  resizeObserver.observe(canvas.value);
});
onBeforeUnmount(() => resizeObserver?.disconnect());
</script>

<template>
  <section class="model-graph-panel" :aria-label="graph.title">
    <div class="model-graph-toolbar">
      <span>拖动或按方向键移动画布</span>
      <div class="model-graph-controls" role="group" aria-label="画布缩放">
        <button class="button compact" type="button" aria-label="缩小" title="缩小" :disabled="!activeFlow || zoom <= minZoom" @click="activeFlow?.zoomOut()">−</button>
        <span class="model-zoom">{{ Math.round(zoom * 100) }}%</span>
        <button class="button compact" type="button" aria-label="放大" title="放大" :disabled="!activeFlow || zoom >= maxZoom" @click="activeFlow?.zoomIn()">+</button>
        <button class="button compact" type="button" :disabled="!activeFlow" @click="fitCanvas">适应画布</button>
      </div>
    </div>
    <div ref="canvas" class="model-canvas" role="region" aria-label="模型结构画布" tabindex="0" @keydown.self="panCanvas">
      <VueFlow
        v-model:nodes="nodes"
        v-model:edges="edges"
        class="model-flow"
        :min-zoom="minZoom"
        :max-zoom="maxZoom"
        :nodes-draggable="false"
        :nodes-connectable="false"
        :edges-focusable="false"
        :edges-reconnectable="false"
        :delete-key-code="null"
        :selection-key-code="null"
        :multi-selection-key-code="null"
        :pan-activation-key-code="null"
        :zoom-on-double-click="false"
        :default-marker-color="'var(--model-edge)'"
        :aria-label-config="ariaLabels"
        @init="initializeFlow"
        @selection-change="selectNode"
        @viewport-change="zoom = $event.zoom"
      >
        <Background color="var(--line)" :gap="23" :size="1" />
        <template #node-model="{ data, selected }">
          <template v-if="data">
            <Handle type="target" :position="Position.Top" :connectable="false" />
            <div class="model-node" :class="[data.model.kind, data.model.trainability, { selected }]">
              <div class="model-node-title">
                <strong>{{ data.model.label }}</strong>
                <Icon v-if="data.model.detail_graph" name="chevron" :size="14" />
              </div>
              <code v-if="data.model.shape" :title="data.model.shape">{{ data.model.shape }}</code>
              <span v-else-if="data.model.trainability">{{ trainabilityLabels[data.model.trainability] }}</span>
              <span v-else-if="data.model.kind !== 'module'">{{ nodeKinds[data.model.kind] }}</span>
            </div>
            <Handle type="source" :position="Position.Bottom" :connectable="false" />
          </template>
        </template>
        <template #edge-data-flow="{ data, label, markerEnd }">
          <BaseEdge
            v-if="data"
            :path="data.path"
            :label="label"
            :label-x="data.labelX"
            :label-y="data.labelY"
            :marker-end="markerEnd"
            :interaction-width="0"
            :label-style="{ fill: 'var(--muted)', fontSize: '12px' }"
            :label-bg-style="{ fill: 'var(--surface-alt)' }"
          />
        </template>
      </VueFlow>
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
.model-zoom { min-width: 3.5em; text-align: center; font-variant-numeric: tabular-nums; }
.model-canvas {
  height: clamp(350px, calc(100dvh - 355px), 640px);
  position: relative;
  background: var(--surface-alt);
}
.model-canvas:focus-visible { outline: 2px solid var(--focus); outline-offset: -3px; }
.model-flow {
  --model-edge: color-mix(in srgb, var(--accent) 67%, var(--surface));
  --xy-edge-stroke: var(--model-edge);
  --xy-edge-stroke-width: 1.45;
  --xy-attribution-background-color: var(--surface);
}
.model-flow :deep(.vue-flow__edge-path) { stroke-linejoin: round; }
.model-flow :deep(.vue-flow__node-model:focus) { outline: none; }
.model-flow :deep(.vue-flow__node-model:focus-visible .model-node) {
  outline: 2px solid var(--focus);
  outline-offset: 3px;
}
.model-flow :deep(.vue-flow__handle) { visibility: hidden; }
.model-node {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  overflow: hidden;
  padding: 6px 10px;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: var(--surface);
  color: var(--ink);
  cursor: pointer;
}
.model-node.input { background: var(--surface-alt); border-style: dashed; border-color: var(--faint); }
.model-node.output { background: var(--soft); border-color: var(--accent); }
.model-node.frozen { border-left: 3px solid var(--faint); }
.model-node.trainable { border-left: 3px solid var(--accent); }
.model-node.selected, .model-node:hover {
  border-color: var(--accent);
  background: var(--hover);
}
.model-node.selected { box-shadow: inset 0 0 0 1px var(--accent); }
.model-node-title { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
.model-node-title strong { font-size: 14px; line-height: 1.2; font-weight: 600; overflow-wrap: anywhere; }
.model-node-title svg { color: var(--accent); }
.model-node code, .model-node > span { font-size: 11px; line-height: 1.2; color: var(--muted); }
.model-node code { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
</style>
