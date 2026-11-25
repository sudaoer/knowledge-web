export interface ModelSummary {
  id: string;
  title: string;
  version: string;
  summary: string;
}

export interface ModelCatalog {
  models: ModelSummary[];
  errors: { id: string; message: string }[];
}

export type Trainability = 'frozen' | 'trainable';

interface ModelNodeBase {
  id: string;
  label: string;
  kind: 'input' | 'module' | 'output';
  parameter_count?: number;
  trainability?: Trainability;
  description?: string;
  detail_graph?: string;
}

export interface ModelNodeV1 extends ModelNodeBase {
  shape?: string;
}

export interface ModelPort {
  id: string;
  label?: string;
}

export interface ModelOutputPort extends ModelPort {
  shape: number[];
}

export interface ModelOperand {
  symbol: string;
  state_key: string;
  kind: 'parameter' | 'buffer';
  shape: number[];
}

export interface ModelNodeV2 extends ModelNodeBase {
  inputs: ModelPort[];
  outputs: ModelOutputPort[];
  state_prefix?: string;
  operation?: { expression: string; operands?: ModelOperand[] };
}

export type ModelNode = ModelNodeV1 | ModelNodeV2;

interface ModelGraphBase {
  id: string;
  title: string;
}

export interface ModelEdgeV1 {
  source: string;
  target: string;
  label?: string;
}

export interface ModelEdgeV2 extends ModelEdgeV1 {
  source_port: string;
  target_port: string;
}

export interface ModelGraphV1 extends ModelGraphBase {
  nodes: ModelNodeV1[];
  edges: ModelEdgeV1[];
}

export interface ModelGraphV2 extends ModelGraphBase {
  nodes: ModelNodeV2[];
  edges: ModelEdgeV2[];
}

export type ModelGraph = ModelGraphV1 | ModelGraphV2;

interface ModelStructureBase extends ModelSummary {
  parameters: number;
  trainable_parameters?: number;
  sources: { label: string; reference: string; href?: string }[];
}

export interface ModelStructureV1 extends ModelStructureBase {
  schema_version: 1;
  graphs: ModelGraphV1[];
}

export interface ModelStructureV2 extends ModelStructureBase {
  schema_version: 2;
  graphs: ModelGraphV2[];
}

export type ModelStructure = ModelStructureV1 | ModelStructureV2;

export const nodeKinds: Record<ModelNode['kind'], string> = {
  input: '输入',
  module: '模块',
  output: '输出',
};

export const trainabilityLabels: Record<Trainability, string> = {
  frozen: '冻结',
  trainable: '可训练',
};
