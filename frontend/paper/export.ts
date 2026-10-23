import type { Annotation, PaperBundle } from "./types";
import { blockAnchor } from "./document";

export function annotationMarkdown(annotation: Annotation, bundle: PaperBundle): string {
  const title = bundle.translations.find((item) => item.id === "meta.title")?.target || bundle.document.metadata.title;
  const escapedTitle = title.replace(/[\\[\]]/g, "\\$&");
  const targets = annotation.targets.map((target) => {
    const anchor = target.field === "meta.abstract" ? "abstract" : target.field === "meta.title" || target.field === "note" ? "" : blockAnchor(target.block_id);
    const note = [...bundle.document.front_matter_notes, ...bundle.document.endnotes].find((item) => item.id === target.block_id);
    const location = target.field === "note" && note ? ` · 原 PDF 第 ${note.page + 1} 页` : target.field === "meta.abstract" ? " · 元数据摘要" : "";
    const href = `library/papers/${encodeURIComponent(bundle.paper_id)}/paper.${target.language}.md${anchor ? `#${encodeURIComponent(anchor)}` : ""}`;
    return `> ${target.exact.replace(/\n/g, "\n> ")}\n\n[${escapedTitle} · ${target.language === "zh-CN" ? "中文" : "原文"}${location}](${href})`;
  });
  return `${targets.join("\n\n")}\n\n${annotation.body ? `${annotation.body}\n\n` : ""}[批注记录](annotations/${annotation.id}.json)\n`;
}
