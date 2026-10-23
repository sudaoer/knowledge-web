import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PaperReader from "../PaperReader.vue";
import { request } from "../api";
import { contentHash } from "./anchors";
import type { Annotation, AnnotationRecord, PaperBundle } from "./types";

vi.mock("../api", async () => ({ ...await vi.importActual("../api"), request: vi.fn() }));
vi.mock("./PdfViewer.vue", () => ({ default: { template: '<div>PDF 阅读器</div>' } }));

const sourceText = "A source paragraph for annotation.";
const paper: PaperBundle = {
  schema_version: 1, paper_id: "paper-one", job_id: "job", bundle_revision: "sha256:new-bundle",
  document: {
    job_id: "job", metadata: { title: "Paper title", creators: ["Author"], date: "2026", publication: "Journal", doi: "", url: "", abstract: "Abstract content.", tags: [] },
    source: { library_prefix: "users/1", item_key: "ABCDEF01", attachment_key: "ABCDEF02", sha256: "a".repeat(64), item_version: 1, original_path: "/private/paper.pdf" } as PaperBundle["document"]["source"],
    blocks: [{ id: "b0001", kind: "paragraph", page: 0, level: 0, source: sourceText, segment_id: "b0001.text", asset: "", caption_source: "", caption_segment_id: "", footnote_source: "", footnote_segment_id: "", members: [], layout: "auto", extra: {} }],
    front_matter_notes: [], endnotes: [], segments: [],
  },
  translations: [{ id: "meta.title", source_hash: "hash", target: "论文标题" }, { id: "meta.abstract", source_hash: "hash", target: "摘要内容。" }, { id: "b0001.text", source_hash: "hash", target: "用来批注的中文段落。" }], media: [],
};
function originalAnnotation(): Annotation {
  return {
    schema_version: 1, id: "c6c1ae66-a837-4940-838c-2ccfe234a136", paper_id: paper.paper_id, bundle_revision: paper.bundle_revision,
    source: { library_prefix: "users/1", item_key: "ABCDEF01", attachment_key: "ABCDEF02", sha256: "a".repeat(64) },
    targets: [{ selector_version: 1, kind: "text", block_id: "b0001", field: "source", language: "en", exact: sourceText, prefix: "", suffix: "", start: 0, end: [...sourceText].length, content_hash: contentHash(sourceText) }],
    body: "已有评论", color: "yellow", created_at: "2026-10-23T09:00:00Z", updated_at: "2026-10-23T09:00:00Z",
  };
}
let apiRecords: AnnotationRecord[];
let wrappers: VueWrapper[];
beforeEach(() => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value), removeItem: (key: string) => storage.delete(key), clear: () => storage.clear() });
  vi.stubGlobal("CSS", { escape: (value: string) => value });
  apiRecords = []; wrappers = []; history.replaceState(null, "", "/");
  vi.stubGlobal("requestAnimationFrame", vi.fn(() => 1)); vi.stubGlobal("cancelAnimationFrame", vi.fn());
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  Object.defineProperty(Element.prototype, "scrollTo", { configurable: true, value: vi.fn() });
  Object.defineProperty(Element.prototype, "scrollBy", { configurable: true, value: vi.fn() });
  Object.defineProperty(Element.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  vi.mocked(request).mockReset();
  vi.mocked(request).mockImplementation(async (url, options) => {
    if (options?.method === "POST" || options?.method === "PUT") return { annotation: JSON.parse(String(options.body)), revision: "saved-revision" };
    if (url.includes("/api/annotations")) return JSON.parse(JSON.stringify(apiRecords));
    if (url.endsWith("/pdf-status")) return { available: false, reason: "缺少源 PDF" };
    if (url.startsWith("/api/papers/")) return { ...paper, paper_id: decodeURIComponent(url.slice("/api/papers/".length)) };
    throw new Error(`未配置测试请求：${url}`);
  });
});
afterEach(() => { wrappers.forEach((wrapper) => wrapper.unmount()); vi.unstubAllGlobals(); window.getSelection()?.removeAllRanges(); });
async function open(paperId = "paper-one") {
  const wrapper = mount(PaperReader, { props: { paperId }, attachTo: document.body }); wrappers.push(wrapper); await flushPromises(); return wrapper;
}
async function button(wrapper: VueWrapper, label: string) {
  const found = wrapper.findAll("button").find((item) => item.text() === label); expect(found, label).toBeTruthy(); await found!.trigger("click"); await flushPromises();
}
async function selectSource(wrapper: VueWrapper) {
  const region = wrapper.get('[data-anchor-region][data-block-id="b0001"][data-language="en"]');
  const node = region.element.querySelector("p")!.firstChild!;
  const range = document.createRange(); range.setStart(node, 2); range.setEnd(node, 18);
  const selection = window.getSelection()!; selection.removeAllRanges(); selection.addRange(range);
  await wrapper.get(".paper-article").trigger("pointerup"); await flushPromises();
}

describe("论文阅读与批注表单", () => {
  it("默认显示正文两种语言，并允许原 PDF 缺失时继续阅读", async () => {
    const wrapper = await open();
    expect(wrapper.get('[data-block-id="b0001"][data-language="en"]').isVisible()).toBe(true);
    expect(wrapper.get('[data-block-id="b0001"][data-language="zh-CN"]').isVisible()).toBe(true);
    await button(wrapper, "原 PDF");
    expect(wrapper.text()).toContain("原 PDF 暂不可用");
    await button(wrapper, "继续阅读正文");
    expect(wrapper.get('[data-block-id="b0001"][data-language="en"]').isVisible()).toBe(true);
  });

  it("创建文字批注，提交码点范围、来源四字段及完整时间", async () => {
    const wrapper = await open(); await selectSource(wrapper);
    await wrapper.get("textarea").setValue("选区评论"); await wrapper.get(".annotation-draft").trigger("submit"); await flushPromises();
    const call = vi.mocked(request).mock.calls.find(([, options]) => options?.method === "POST")!;
    const saved = JSON.parse(String(call[1]?.body)) as Annotation;
    expect(saved.targets[0]).toMatchObject({ exact: "source paragraph", start: 2, end: 18, language: "en" });
    expect(Object.keys(saved.source).sort()).toEqual(["attachment_key", "item_key", "library_prefix", "sha256"]);
    expect(saved.body).toBe("选区评论"); expect(saved.created_at).toMatch(/Z$/); expect(wrapper.text()).toContain("批注已保存。");
  });

  it("读取 Vue 响应式批注后可编辑评论，携带原版本进行保存", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("已有评论");
    await wrapper.get("textarea").setValue("修改评论"); await wrapper.get(".annotation-draft").trigger("submit"); await flushPromises();
    const call = vi.mocked(request).mock.calls.find(([, options]) => options?.method === "PUT")!;
    expect(call[1]?.headers).toEqual({ "If-Match": '"original-revision"' });
    expect(JSON.parse(String(call[1]?.body)).body).toBe("修改评论");
  });

  it("旧来源批注保留评论编辑，并在手动重新绑定时使用当前四字段来源", async () => {
    const old = originalAnnotation(); old.source.sha256 = "b".repeat(64); old.bundle_revision = "old-revision";
    apiRecords = [{ annotation: old, revision: "original-revision" }];
    const wrapper = await open(); expect(wrapper.text()).toContain("需要重新定位"); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("保留旧锚点"); await wrapper.get(".annotation-draft").trigger("submit"); await flushPromises();
    let call = vi.mocked(request).mock.calls.filter(([, options]) => options?.method === "PUT").at(-1)!;
    expect(JSON.parse(String(call[1]?.body)).source.sha256).toBe("b".repeat(64));
    await button(wrapper, "重新绑定"); await selectSource(wrapper); await wrapper.get(".annotation-draft").trigger("submit"); await flushPromises();
    call = vi.mocked(request).mock.calls.filter(([, options]) => options?.method === "PUT").at(-1)!;
    const saved = JSON.parse(String(call[1]?.body)) as Annotation;
    expect(saved.source.sha256).toBe("a".repeat(64)); expect(saved.bundle_revision).toBe(paper.bundle_revision);
    expect(Object.keys(saved.source).sort()).toEqual(["attachment_key", "item_key", "library_prefix", "sha256"]);
    expect(saved.targets[0].exact).toBe("source paragraph");
  });

  it("切换论文立即保存旧草稿，新论文不会覆盖它，回到原论文可恢复", async () => {
    const wrapper = await open(); await selectSource(wrapper); await wrapper.get("textarea").setValue("尚未保存的第一篇评论");
    await wrapper.setProps({ paperId: "paper-two" }); await flushPromises();
    expect(JSON.parse(localStorage.getItem("knowledge-annotation-draft:paper-one")!).annotation.body).toBe("尚未保存的第一篇评论");
    expect(wrapper.find("textarea").exists()).toBe(false);
    expect(localStorage.getItem("knowledge-annotation-draft:")).toBeNull();
    await wrapper.setProps({ paperId: "paper-one" }); await flushPromises();
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("尚未保存的第一篇评论");
    expect(wrapper.text()).toContain("已恢复尚未保存的批注草稿。");
  });
});
