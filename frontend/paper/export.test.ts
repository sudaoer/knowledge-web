import { describe, expect, it } from "vitest";
import { annotationMarkdown } from "./export";
import type { Annotation, AnnotationTarget, PaperBundle } from "./types";

const bundle: PaperBundle = {
  schema_version: 1, paper_id: "paper-renamed-abcdef01", job_id: "job", bundle_revision: "sha256:revision",
  document: {
    job_id: "job", metadata: { title: "Title [1]", creators: [], date: "", publication: "", doi: "", url: "", abstract: "Abstract", tags: [] },
    source: { library_prefix: "users/1", item_key: "ABCDEF01", attachment_key: "ABCDEF02", sha256: "a".repeat(64) }, blocks: [], segments: [], front_matter_notes: [],
    endnotes: [{ id: "note1", kind: "endnote", marker: "1", source: "Note text", segment_id: "", url: "", page: 8 }],
  }, translations: [], media: [],
};
const target: AnnotationTarget = { selector_version: 1, kind: "text", block_id: "b0003", field: "source", language: "zh-CN", content_hash: "a".repeat(64), exact: "摘录\n下一行", prefix: "", suffix: "", start: 0, end: 6 };
function annotation(next: Partial<AnnotationTarget> = {}): Annotation {
  return { schema_version: 1, id: "c6c1ae66-a837-4940-838c-2ccfe234a136", paper_id: "old-title-abcdef01", bundle_revision: "old", source: bundle.document.source, targets: [{ ...target, ...next }], body: "阅读评论", color: "yellow", created_at: "2026-10-23T09:00:00Z", updated_at: "2026-10-23T09:00:00Z" };
}

describe("批注摘录导出", () => {
  it("保留多行摘录、评论、当前论文标准块链接及独立批注文件回链", () => {
    const result = annotationMarkdown(annotation(), bundle);
    expect(result).toContain("> 摘录\n> 下一行");
    expect(result).toContain("阅读评论");
    expect(result).toContain("[Title \\[1\\] · 中文](library/papers/paper-renamed-abcdef01/paper.zh-CN.md#block-b0003)");
    expect(result).toContain("[批注记录](annotations/c6c1ae66-a837-4940-838c-2ccfe234a136.json)");
  });

  it("元数据摘要使用已生成的 abstract 锚点，并标明摘要来源", () => {
    const result = annotationMarkdown(annotation({ block_id: "meta.abstract", field: "meta.abstract" }), bundle);
    expect(result).toContain("元数据摘要");
    expect(result).toContain("paper.zh-CN.md#abstract)");
    expect(result).not.toContain("#block-meta");
  });

  it("无块锚点的尾注注明 PDF 页码，不构造不存在的 Markdown 锚点", () => {
    const result = annotationMarkdown(annotation({ block_id: "note1", field: "note", language: "en" }), bundle);
    expect(result).toContain("原 PDF 第 9 页");
    expect(result).toContain("paper.en.md)");
    expect(result).not.toContain("#block-note1");
  });
});
