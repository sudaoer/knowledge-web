// 正文去重沿用 PDF2HTML frontend/App.vue，提交 1c8c344476fc26bca4aa61ddebb56a514cff1733。
// Copyright (c) 2026 sudaoer；MIT 许可全文见 ./LICENSE.pdf2html。
import type { DocumentBlock, PaperBundle } from "./types";

export function bodyBlocks(bundle: PaperBundle): DocumentBlock[] {
  const document = bundle.document;
  const blocks = document.blocks.filter((block) => !["document_title", "abstract_heading", "abstract_body"].includes(String(block.extra.front_matter_role ?? "")));
  const introduction = blocks.findIndex((block) => block.kind === "heading" && block.source.replace(/^(?:\d+(?:\.\d+)*\.?|[IVXLCDM]+\.)\s*/, "").trim().toLowerCase() === "introduction");
  if (introduction < 0) return blocks;
  const abstract = blocks.findIndex((block, index) => index < introduction && block.kind === "paragraph" && /^Abstract\b/i.test(block.source));
  if (!document.metadata.abstract && abstract < 0) return blocks;
  const section = blocks.findIndex((block, index) => index < introduction && block.kind === "heading" && !["abstract", "summary", "article info", "article information", "keywords"].includes(block.source.trim().toLowerCase()));
  return [
    ...blocks.slice(0, introduction).filter((block, index) => (!document.metadata.abstract && index >= abstract) || (section >= 0 && index >= section) || String(block.extra.front_matter_role ?? "") === "keywords" || (block.kind === "paragraph" && block.source.toLowerCase().includes("http"))),
    ...blocks.slice(introduction),
  ];
}

export function blockAnchor(id: string): string {
  return id.startsWith("meta.") ? id : `block-${id}`;
}
