import { Graph, layout, type EdgeLabel, type GraphLabel, type NodeLabel } from '@dagrejs/dagre';
import { MarkerType, type Edge, type Node, type Rect } from '@xyflow/vue';
import type { ModelGraph, ModelNode } from './types';

export type ModelFlowNode = Node<{ model: ModelNode }, 'model'>;
export type ModelFlowEdge = Edge<{ path: string; labelX?: number; labelY?: number }, 'data-flow'>;

const nodeWidth = 190;
const nodeHeight = 61;

function labelWidth(label: string): number {
  return Array.from(label).reduce((width, character) => width + (character.codePointAt(0)! > 127 ? 13 : 7), 10);
}

export function layoutModelGraph(graph: ModelGraph, selectedId?: string): {
  nodes: ModelFlowNode[];
  edges: ModelFlowEdge[];
  bounds: Rect;
} {
  const positions = new Graph<GraphLabel, NodeLabel, EdgeLabel>({ multigraph: true });
  positions.setGraph({ rankdir: 'TB', nodesep: 36, ranksep: 29, edgesep: 16 });
  for (const node of graph.nodes) positions.setNode(node.id, { width: nodeWidth, height: nodeHeight });
  const links = graph.edges.map((edge, index) => ({ ...edge, id: `edge-${index}` }));
  for (const { id, source, target, label } of links) {
    positions.setEdge(source, target, label ? { width: labelWidth(label), height: 17, labelpos: 'c' } : {}, id);
  }
  layout(positions);

  const nodes = graph.nodes.map((node): ModelFlowNode => {
    const { x = 0, y = 0 } = positions.node(node.id);
    return {
      id: node.id,
      type: 'model',
      data: { model: node },
      width: nodeWidth,
      height: nodeHeight,
      position: { x: x - nodeWidth / 2, y: y - nodeHeight / 2 },
      selected: node.id === selectedId,
      ariaLabel: node.label,
      domAttributes: { role: 'button', 'aria-roledescription': '模型节点' },
    };
  });
  const nodeLabels = new Map(graph.nodes.map(node => [node.id, node.label]));
  const edges = links.map(({ id, source, target, label }): ModelFlowEdge => {
    const { points = [], x, y } = positions.edge(source, target, id);
    const path = points.map(({ x, y }, index) => `${index ? 'L' : 'M'} ${x} ${y}`).join(' ');
    return {
      id,
      source,
      target,
      label,
      type: 'data-flow',
      selectable: false,
      ariaLabel: `从 ${nodeLabels.get(source)} 流向 ${nodeLabels.get(target)}${label ? `，${label}` : ''}`,
      domAttributes: { 'aria-roledescription': '数据连线' },
      markerEnd: { type: MarkerType.ArrowClosed, width: 11, height: 11 },
      data: { path, labelX: x, labelY: y },
    };
  });
  const { width = nodeWidth, height = nodeHeight } = positions.graph();
  return { nodes, edges, bounds: { x: 0, y: 0, width, height } };
}
