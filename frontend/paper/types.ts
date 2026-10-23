// 论文文档字段取自 PDF2HTML，提交 1c8c344476fc26bca4aa61ddebb56a514cff1733。
// Copyright (c) 2026 sudaoer；MIT 许可全文见 ./LICENSE.pdf2html。
export type Language = "en" | "zh-CN";
export type ReaderMode = Language | "bilingual";
export type AnnotationColor = "yellow" | "green" | "blue" | "pink";
export type TargetField = "source" | "caption" | "footnote" | "meta.title" | "meta.abstract" | "note";

export interface PaperMetadata {
  title: string;
  creators: string[];
  date: string;
  publication: string;
  doi: string;
  url: string;
  abstract: string;
  tags: string[];
}

export interface SourceIdentity {
  library_prefix: string;
  item_key: string;
  attachment_key: string;
  sha256: string;
}

export interface FigureMember {
  id: string;
  asset: string;
  label: string;
  page: number;
  bbox: number[];
}

export interface DocumentBlock {
  id: string;
  kind: string;
  page: number;
  level: number;
  source: string;
  segment_id: string;
  asset: string;
  caption_source: string;
  caption_segment_id: string;
  footnote_source: string;
  footnote_segment_id: string;
  members: FigureMember[];
  layout: "auto" | "row" | "column" | "grid";
  extra: Record<string, unknown>;
}

export interface DocumentNote {
  id: string;
  kind: "author_note" | "copyright" | "endnote";
  marker: string;
  page: number;
  source: string;
  segment_id: string;
  url: string;
}

export interface PaperBundle {
  schema_version: 1;
  bundle_revision: string;
  paper_id: string;
  job_id: string;
  document: {
    job_id: string;
    metadata: PaperMetadata;
    source: SourceIdentity;
    blocks: DocumentBlock[];
    segments: { id: string; source: string; source_hash: string; role: string }[];
    front_matter_notes: DocumentNote[];
    endnotes: DocumentNote[];
  };
  translations: { id: string; source_hash: string; target: string }[];
  media: { asset: string; path: string; sha256: string; size: number; media_type: string }[];
}

export interface AnnotationTarget {
  selector_version: 1;
  kind: "text" | "block";
  block_id: string;
  field: TargetField;
  language: Language;
  content_hash: string;
  exact: string;
  prefix: string;
  suffix: string;
  start: number;
  end: number;
}

export interface Annotation {
  schema_version: 1;
  id: string;
  paper_id: string;
  bundle_revision: string;
  source: SourceIdentity;
  targets: AnnotationTarget[];
  body: string;
  color: AnnotationColor;
  created_at: string;
  updated_at: string;
}

export interface AnnotationRecord {
  annotation: Annotation;
  revision: string;
}

export interface PdfStatus {
  available: boolean;
  reason?: string;
  sha256?: string;
}
