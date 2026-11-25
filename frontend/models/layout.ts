import { MarkerType, type Edge, type Node, type Rect } from '@xyflow/vue';
import Elk, { type ELK, type ElkEdgeSection, type ElkExtendedEdge, type ElkNode, type ElkPort } from 'elkjs/lib/elk-api.js';
import ElkWorker from 'elkjs/lib/elk-worker.min.js?worker';
import type { ModelEdgeV1, ModelEdgeV2, ModelGraph, ModelNode, ModelNodeV2, ModelOperand, ModelStructure } from './types';

interface ModelPortShape { id: string; label?: string; shape: string }

export type ModelFlowNodeData = {
  model?: ModelNode;
  expanded?: boolean;
  groupTitle?: string;
  inputShapes?: ModelPortShape[];
  outputShapes?: ModelPortShape[];
  statePrefix?: string;
  operands?: ModelOperand[];
  weight?: ModelOperand;
};

export type ModelFlowNode = Node<ModelFlowNodeData, 'model'>;
export type ModelFlowEdge = Edge<{
  path: string;
  labelX?: number;
  labelY?: number;
  sourcePort?: string;
  targetPort?: string;
  weight?: boolean;
}, 'data-flow'>;

export interface ModelFlowLayout {
  nodes: ModelFlowNode[];
  edges: ModelFlowEdge[];
  bounds: Rect;
  positions: ReadonlyMap<string, Rect>;
}

interface EdgeEndpoint { node: string; elkId: string; port?: string }
interface EdgeData {
  source: EdgeEndpoint;
  target: EdgeEndpoint;
  label?: string;
  weight?: boolean;
}

const nodeWidth = 190;
const nodeHeight = 61;
const layoutOptions = {
  'elk.algorithm': 'layered',
  'elk.direction': 'DOWN',
  'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
  'elk.edgeRouting': 'ORTHOGONAL',
  'elk.spacing.nodeNode': '36',
  'elk.layered.spacing.nodeNodeBetweenLayers': '29',
  'elk.layered.mergeHierarchyEdges': 'false',
  'elk.json.shapeCoords': 'PARENT',
  'elk.json.edgeCoords': 'ROOT',
};
const groupOptions = { 'elk.padding': '[top=64,left=24,bottom=24,right=24]' };

let engine: { elk: ELK; worker: Worker } | undefined;

function isPortNode(node: ModelNode): node is ModelNodeV2 {
  return 'outputs' in node;
}

function isPortEdge(edge: ModelEdgeV1 | ModelEdgeV2): edge is ModelEdgeV2 {
  return 'source_port' in edge;
}

function instanceId(parentId: string | undefined, id: string): string {
  return parentId ? `${parentId}/${id}` : id;
}

function joinStateKey(prefix: string | undefined, key: string | undefined): string | undefined {
  return prefix && key ? `${prefix}.${key}` : prefix ?? key;
}

function formatShape(shape: number[]): string {
  return `[${shape.join(', ')}]`;
}

function stripBatch(shape: string): string {
  return shape.replace(/\[\s*B(?:\s*,\s*([^\]]*?))?\s*\]/g, (_match, dimensions: string | undefined) => `[${dimensions ?? ''}]`);
}

function portId(node: string, direction: 'in' | 'out', port: string): string {
  return `${node}/@${direction}/${port}`;
}

function elkPort(node: string, direction: 'in' | 'out', port: string): ElkPort {
  return {
    id: portId(node, direction, port), width: 0, height: 0,
    layoutOptions: { 'elk.port.side': direction === 'in' ? 'NORTH' : 'SOUTH' },
  };
}

function resolveEndpoint(id: string, port: string | undefined, direction: 'in' | 'out', expanded: boolean): EdgeEndpoint {
  if (!port) return { node: id, elkId: id };
  const node = expanded ? instanceId(id, port) : id;
  const value = expanded ? 'value' : port;
  return { node, elkId: portId(node, direction, value), port: value };
}

function incomingShapeIndex(graph: ModelGraph): Map<string, Map<string, string>> {
  const outputShapes = new Map<string, Map<string, string>>();
  for (const node of graph.nodes) {
    if (isPortNode(node)) outputShapes.set(node.id, new Map(node.outputs.map(port => [port.id, formatShape(port.shape)])));
  }
  const incoming = new Map<string, Map<string, string>>();
  for (const edge of graph.edges) {
    if (!isPortEdge(edge)) continue;
    const shape = outputShapes.get(edge.source)?.get(edge.source_port);
    if (shape === undefined) throw new Error(`图 ${graph.title} 的连线缺少源张量形状。`);
    let ports = incoming.get(edge.target);
    if (!ports) {
      ports = new Map();
      incoming.set(edge.target, ports);
    }
    ports.set(edge.target_port, shape);
  }
  return incoming;
}

function createNodeData(node: ModelNode, incoming: Map<string, string> | undefined, parentPrefix?: string): ModelFlowNodeData {
  if (!isPortNode(node)) {
    return { model: node, outputShapes: node.shape === undefined ? [] : [{ id: 'value', shape: stripBatch(node.shape) }] };
  }
  const statePrefix = joinStateKey(parentPrefix, node.state_prefix);
  const inputShapes = node.inputs.map(port => {
    const shape = incoming?.get(port.id);
    if (shape === undefined) throw new Error(`节点 ${node.label} 的输入缺少张量形状。`);
    return { ...port, shape };
  });
  return {
    model: node,
    inputShapes,
    outputShapes: node.outputs.map(port => ({ ...port, shape: formatShape(port.shape) })),
    statePrefix,
    operands: node.operation?.operands?.map(operand => ({
      ...operand, state_key: joinStateKey(statePrefix, operand.state_key) ?? operand.state_key,
    })),
  };
}

function createElkNode(id: string, data: ModelFlowNodeData, parentId: string | undefined, selectedId?: string): ElkNode {
  const shapeRows = data.outputShapes?.length || data.inputShapes?.length || 0;
  const box: ElkNode = { id, width: nodeWidth, height: Math.max(nodeHeight, 52 + 14 * shapeRows) };
  const node = data.model;
  if (!node || !isPortNode(node) || data.expanded) return box;

  const inputs = node.kind === 'input' && parentId ? ['value'] : node.inputs.map(port => port.id);
  const outputs = node.kind === 'output' && parentId ? ['value'] : node.outputs.map(port => port.id);
  const operands = id === selectedId ? (data.operands ?? []).map((_operand, index) => `@operand/${index}`) : [];
  box.ports = [
    ...inputs.concat(operands).map(port => elkPort(id, 'in', port)),
    ...outputs.map(port => elkPort(id, 'out', port)),
  ];
  box.layoutOptions = { 'elk.portConstraints': 'FIXED_SIDE' };
  return box;
}

function labelWidth(label: string): number {
  return Array.from(label).reduce((width, character) => width + ((character.codePointAt(0) ?? 0) > 127 ? 13 : 7), 10);
}

function buildElkGraph(model: ModelStructure, expanded: ReadonlySet<string>, selectedId?: string) {
  const graphById = new Map(model.graphs.map(graph => [graph.id, graph]));
  const nodeData = new Map<string, ModelFlowNodeData>();
  const edgeData = new Map<string, EdgeData>();
  const elkEdges: ElkExtendedEdge[] = [];

  function addEdge(id: string, data: EdgeData): void {
    const edge: ElkExtendedEdge = { id, sources: [data.source.elkId], targets: [data.target.elkId] };
    if (data.label) edge.labels = [{ id: `${id}/label`, text: data.label, width: labelWidth(data.label), height: 17 }];
    edgeData.set(id, data);
    elkEdges.push(edge);
  }

  function buildChildren(graph: ModelGraph, parentId?: string, statePrefix?: string): ElkNode[] {
    const children: ElkNode[] = [];
    const incoming = incomingShapeIndex(graph);
    for (const node of graph.nodes) {
      const id = instanceId(parentId, node.id);
      const data = createNodeData(node, incoming.get(node.id), statePrefix);
      const child = node.detail_graph ? graphById.get(node.detail_graph) : undefined;
      data.expanded = child !== undefined && expanded.has(id);
      data.groupTitle = child?.title;
      nodeData.set(id, data);
      const box = createElkNode(id, data, parentId, selectedId);
      if (child && data.expanded) {
        box.children = buildChildren(child, id, data.statePrefix);
        box.layoutOptions = groupOptions;
      }
      children.push(box);

      if (id !== selectedId) continue;
      for (const [index, operand] of (data.operands ?? []).entries()) {
        const weightId = `${id}/@weight/${index}`;
        nodeData.set(weightId, { weight: operand });
        children.push({ id: weightId, width: nodeWidth, height: nodeHeight });
        addEdge(`@weight-edge/${id}/${index}`, {
          source: { node: weightId, elkId: weightId },
          target: { node: id, elkId: portId(id, 'in', `@operand/${index}`), port: operand.symbol },
          label: operand.symbol,
          weight: true,
        });
      }
    }
    for (const [index, edge] of graph.edges.entries()) {
      const source = instanceId(parentId, edge.source);
      const target = instanceId(parentId, edge.target);
      addEdge(`@edge/${instanceId(parentId, String(index))}`, {
        source: resolveEndpoint(source, isPortEdge(edge) ? edge.source_port : undefined, 'out', nodeData.get(source)?.expanded ?? false),
        target: resolveEndpoint(target, isPortEdge(edge) ? edge.target_port : undefined, 'in', nodeData.get(target)?.expanded ?? false),
        label: edge.label,
      });
    }
    return children;
  }

  const overview = graphById.get('overview');
  if (!overview) throw new Error('缺少模型总览图。');
  const graph: ElkNode = { id: '@model', children: buildChildren(overview), edges: elkEdges, layoutOptions };
  return { graph, nodeData, edgeData };
}

function edgePath(sections: ElkEdgeSection[] | undefined): string {
  const start = sections?.find(section => !section.incomingSections?.length);
  if (!start || !sections) throw new Error('布局结果缺少连线路径。');
  const points = [start.startPoint, ...(start.bendPoints ?? []), start.endPoint];
  const byId = new Map(sections.map(section => [section.id, section]));
  let nextId = start.outgoingSections?.[0];
  while (nextId) {
    const section = byId.get(nextId);
    if (!section) throw new Error('布局结果中的连线路径不连续。');
    byId.delete(nextId);
    points.push(...(section.bendPoints ?? []), section.endPoint);
    nextId = section.outgoingSections?.[0];
  }
  return points.map(({ x, y }, index) => `${index ? 'L' : 'M'} ${x} ${y}`).join(' ');
}

function position(node: ElkNode, x = 0, y = 0): Rect {
  if (node.width === undefined || node.height === undefined) throw new Error('布局结果缺少节点尺寸。');
  return { x: x + (node.x ?? 0), y: y + (node.y ?? 0), width: node.width, height: node.height };
}

async function arrangeGraph(graph: ElkNode): Promise<ElkNode> {
  if (!engine) {
    const worker = new ElkWorker();
    engine = { worker, elk: new Elk({ algorithms: ['layered'], workerFactory: () => worker }) };
  }
  const runtime = engine;
  const controller = new AbortController();
  const failure = new Promise<never>((_resolve, reject) => {
    function stopWorker() {
      if (engine === runtime) {
        runtime.worker.terminate();
        engine = undefined;
      }
      reject(new Error('模型布局进程已停止，请重试。'));
    }
    runtime.worker.addEventListener('error', stopWorker, { signal: controller.signal });
    runtime.worker.addEventListener('messageerror', stopWorker, { signal: controller.signal });
  });
  try {
    return await Promise.race([runtime.elk.layout(graph), failure]);
  } finally {
    controller.abort();
  }
}

export async function layoutModelGraph(model: ModelStructure, expanded: ReadonlySet<string>, selectedId?: string): Promise<ModelFlowLayout> {
  const { graph, nodeData, edgeData } = buildElkGraph(model, expanded, selectedId);
  const arranged = await arrangeGraph(graph);
  const positions = new Map<string, Rect>();
  const nodes: ModelFlowNode[] = [];
  let edgeLayer = 1;

  function addNodes(parent: ElkNode, depth: number, parentId?: string): void {
    const origin = parentId ? positions.get(parentId) : undefined;
    for (const box of parent.children ?? []) {
      const data = nodeData.get(box.id);
      if (!data) throw new Error('布局结果引用了未知节点。');
      const { x, y, width, height } = position(box);
      positions.set(box.id, { x: x + (origin?.x ?? 0), y: y + (origin?.y ?? 0), width, height });
      if (data.expanded) edgeLayer = Math.max(edgeLayer, depth + 1);
      nodes.push({
        id: box.id, type: 'model', data, parentId, position: { x, y }, width, height,
        zIndex: data.expanded ? depth : undefined,
        selectable: false, focusable: false, selected: box.id === selectedId,
      });
      addNodes(box, depth + 1, box.id);
    }
  }

  addNodes(arranged, 0);
  for (const node of nodes) if (node.zIndex === undefined) node.zIndex = edgeLayer + 1;
  const edges = (arranged.edges ?? []).map((edge): ModelFlowEdge => {
    const data = edgeData.get(edge.id);
    if (!data) throw new Error('布局结果引用了未知连线。');
    const source = nodeData.get(data.source.node);
    const target = nodeData.get(data.target.node);
    const label = edge.labels?.[0];
    return {
      id: edge.id, type: 'data-flow', source: data.source.node, target: data.target.node, label: data.label,
      zIndex: edgeLayer, selectable: false,
      ariaLabel: `从 ${source?.model?.label ?? source?.weight?.symbol} 流向 ${target?.model?.label}${data.label ? `，${data.label}` : ''}`,
      domAttributes: { 'aria-roledescription': data.weight ? '权重连线' : '数据连线' },
      markerEnd: { type: MarkerType.ArrowClosed, width: 11, height: 11, color: data.weight ? 'var(--model-weight-edge)' : undefined },
      data: {
        path: edgePath(edge.sections),
        labelX: label?.x === undefined ? undefined : label.x + (label.width ?? 0) / 2,
        labelY: label?.y === undefined ? undefined : label.y + (label.height ?? 0) / 2,
        sourcePort: data.source.port, targetPort: data.target.port, weight: data.weight,
      },
    };
  });
  return { nodes, edges, bounds: position(arranged), positions };
}
