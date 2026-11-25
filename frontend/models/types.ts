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

export interface ModelNode {
  id: string;
  label: string;
  kind: 'input' | 'module' | 'output';
  shape?: string;
  parameter_count?: number;
  trainability?: 'frozen' | 'trainable';
  description?: string;
  detail_graph?: string;
}

export interface ModelGraph {
  id: string;
  title: string;
  nodes: ModelNode[];
  edges: { source: string; target: string; label?: string }[];
}

export interface ModelStructure extends ModelSummary {
  schema_version: 1;
  parameters: number;
  trainable_parameters?: number;
  sources: { label: string; reference: string; href?: string }[];
  graphs: ModelGraph[];
}

export const nodeKinds: Record<ModelNode['kind'], string> = {
  input: '输入',
  module: '模块',
  output: '输出',
};

export const trainabilityLabels: Record<NonNullable<ModelNode['trainability']>, string> = {
  frozen: '冻结',
  trainable: '可训练',
};
