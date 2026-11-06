import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PaperReader from "../PaperReader.vue";
import { ApiError, request } from "../api";
import { contentHash } from "./anchors";
import type { Annotation, AnnotationRecord, PaperBundle } from "./types";

vi.mock("../api", async () => ({ ...await vi.importActual("../api"), request: vi.fn() }));
vi.mock("./PdfViewer.vue", () => ({ __esModule: true, default: { template: '<div>PDF 阅读器</div>' } }));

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
let apiPaper: PaperBundle;
let revisionCounter: number;
const copy = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
interface ReaderApi { flushPendingEdits(): Promise<boolean>; synchronize(): Promise<void>; hasPendingEdits: boolean }
function reader(wrapper: VueWrapper): ReaderApi { return wrapper.vm as unknown as ReaderApi; }
function mutations(method = "PUT") { return vi.mocked(request).mock.calls.filter(([, options]) => options?.method === method); }
async function advance(milliseconds: number) { await vi.advanceTimersByTimeAsync(milliseconds); await flushPromises(); }
async function mockApi(url: string, options?: RequestInit): Promise<unknown> {
  if (options?.method === "POST" || options?.method === "PUT") {
    const annotation = JSON.parse(String(options.body)) as Annotation;
    const record = { annotation, revision: `saved-${++revisionCounter}` };
    apiRecords = [...apiRecords.filter((item) => item.annotation.id !== annotation.id), record];
    return copy(record);
  }
  if (url.startsWith("/api/annotations/")) {
    const record = apiRecords.find((item) => item.annotation.id === url.split("/").at(-1));
    if (!record) throw new ApiError(404, "批注不存在");
    return copy(record);
  }
  if (url.includes("/api/annotations")) return copy(apiRecords);
  if (url.endsWith("/pdf-status")) return { available: false, reason: "缺少源 PDF" };
  if (url.startsWith("/api/papers/")) return { ...copy(apiPaper), paper_id: decodeURIComponent(url.slice("/api/papers/".length)) };
  throw new Error(`未配置测试请求：${url}`);
}
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"] });
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value), removeItem: (key: string) => storage.delete(key), clear: () => storage.clear() });
  vi.stubGlobal("CSS", { escape: (value: string) => value });
  apiRecords = []; apiPaper = copy(paper); revisionCounter = 0; wrappers = []; history.replaceState(null, "", "/");
  vi.stubGlobal("requestAnimationFrame", vi.fn(() => 1)); vi.stubGlobal("cancelAnimationFrame", vi.fn());
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  Object.defineProperty(Element.prototype, "scrollTo", { configurable: true, value: vi.fn() });
  Object.defineProperty(Element.prototype, "scrollBy", { configurable: true, value: vi.fn() });
  Object.defineProperty(Element.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  vi.mocked(request).mockReset();
  vi.mocked(request).mockImplementation(mockApi as typeof request);
});
afterEach(() => { wrappers.forEach((wrapper) => wrapper.unmount()); vi.useRealTimers(); vi.unstubAllGlobals(); window.getSelection()?.removeAllRanges(); });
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
  it("持续滚动时立即更新页码和百分比，停止后才保存阅读位置", async () => {
    apiPaper.document.blocks.push({ ...copy(apiPaper.document.blocks[0]), id: "b0002", page: 2, segment_id: "b0002.text" });
    const wrapper = await open();
    const scroller = wrapper.get(".paper-scroll");
    const element = scroller.element as HTMLElement;
    Object.defineProperties(element, { scrollHeight: { configurable: true, value: 2100 }, clientHeight: { configurable: true, value: 600 } });
    element.getBoundingClientRect = () => new DOMRect(0, 0, 800, 600);
    for (const [index, block] of wrapper.findAll("[data-paper-block]").entries()) {
      const top = [0, 100, 200, 700][index];
      const height = [100, 100, 500, 1400][index];
      block.element.getBoundingClientRect = () => new DOMRect(0, top - element.scrollTop, 800, height);
    }
    const key = "knowledge-reading:users/1:ABCDEF01:ABCDEF02";
    localStorage.removeItem(key);
    element.scrollTop = 300;
    await scroller.trigger("scroll");
    expect(wrapper.get(".reading-progress").text()).toBe("原文第 1 页 · 20%");
    await advance(179);
    expect(localStorage.getItem(key)).toBeNull();
    element.scrollTop = 900;
    await scroller.trigger("scroll");
    expect(wrapper.get(".reading-progress").text()).toBe("原文第 3 页 · 60%");
    await advance(179);
    expect(localStorage.getItem(key)).toBeNull();
    await advance(1);
    expect(JSON.parse(localStorage.getItem(key)!)).toMatchObject({ block: "b0002", offset: 224 });
  });

  it("滚动超出边界时百分比保持在零到一百之间，无滚动空间时为零", async () => {
    const wrapper = await open();
    const scroller = wrapper.get(".paper-scroll");
    const element = scroller.element as HTMLElement;
    Object.defineProperties(element, { scrollHeight: { configurable: true, value: 2100 }, clientHeight: { configurable: true, value: 600 } });
    for (const [scrollTop, percentage] of [[-40, 0], [2000, 100]]) {
      element.scrollTop = scrollTop;
      await scroller.trigger("scroll");
      expect(wrapper.get(".reading-progress").text()).toContain(`· ${percentage}%`);
    }
    Object.defineProperty(element, "scrollHeight", { configurable: true, value: 600 });
    element.scrollTop = 0;
    await scroller.trigger("scroll");
    expect(wrapper.get(".reading-progress").text()).toContain("· 0%");
  });

  it("正文布局变化后无需继续滚动即可更新阅读百分比", async () => {
    let resize = () => {};
    vi.stubGlobal("ResizeObserver", class {
      constructor(callback: () => void) { resize = callback; }
      observe() {}
      disconnect() {}
    });
    const wrapper = await open();
    const scroller = wrapper.get(".paper-scroll");
    const element = scroller.element as HTMLElement;
    Object.defineProperties(element, { scrollHeight: { configurable: true, value: 2100 }, clientHeight: { configurable: true, value: 600 } });
    element.scrollTop = 600;
    await scroller.trigger("scroll");
    expect(wrapper.get(".reading-progress").text()).toContain("· 40%");
    Object.defineProperty(element, "scrollHeight", { configurable: true, value: 3600 });
    resize();
    await flushPromises();
    expect(wrapper.get(".reading-progress").text()).toContain("· 20%");
  });

  it("默认显示正文两种语言，并允许原 PDF 缺失时继续阅读", async () => {
    const wrapper = await open();
    expect(wrapper.get('[data-block-id="b0001"][data-language="en"]').isVisible()).toBe(true);
    expect(wrapper.get('[data-block-id="b0001"][data-language="zh-CN"]').isVisible()).toBe(true);
    await button(wrapper, "原 PDF");
    expect(wrapper.text()).toContain("原 PDF 暂不可用");
    await button(wrapper, "继续阅读正文");
    expect(wrapper.get('[data-block-id="b0001"][data-language="en"]').isVisible()).toBe(true);
  });

  it("选择文字只提供添加动作，点击后创建且后续评论与颜色自动保存", async () => {
    const wrapper = await open(); await selectSource(wrapper);
    expect(mutations("POST")).toHaveLength(0);
    expect(wrapper.find("textarea").exists()).toBe(false);
    await button(wrapper, "添加批注");
    const created = JSON.parse(String(mutations("POST")[0][1]?.body)) as Annotation;
    expect(created.targets[0]).toMatchObject({ exact: "source paragraph", start: 2, end: 18, language: "en" });
    expect(Object.keys(created.source).sort()).toEqual(["attachment_key", "item_key", "library_prefix", "sha256"]);
    expect(created.created_at).toMatch(/Z$/);
    await wrapper.get("textarea").setValue("选区评论");
    await wrapper.get('input[value="green"]').setValue(true);
    await advance(499); expect(mutations()).toHaveLength(0);
    await advance(1);
    expect(apiRecords[0].annotation).toMatchObject({ body: "选区评论", color: "green", id: created.id });
    expect(wrapper.get(".annotation-save-state").text()).toBe("已自动保存");
    expect(wrapper.find("textarea").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("保存批注");
  });

  it("已有批注自动携带原版本，持续输入最长两秒提交一次", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("已有评论");
    for (let i = 0; i < 5; i++) { await wrapper.get("textarea").setValue(`输入${i}`); await advance(400); }
    expect(mutations()).toHaveLength(1);
    expect(mutations()[0][1]?.headers).toEqual({ "If-Match": '\"original-revision\"' });
    expect(apiRecords[0].annotation.body).toBe("输入4");
  });

  it("请求期间仍可输入，串行提交余下改动且响应不覆盖新内容", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    let release!: (value: AnnotationRecord) => void;
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (options?.method === "PUT" && !release) return await new Promise<AnnotationRecord>((resolve) => { release = resolve; });
      return await mockApi(url, options);
    });
    await wrapper.get("textarea").setValue("第一版");
    await advance(500);
    expect(reader(wrapper).hasPendingEdits).toBe(true);
    expect(wrapper.get("textarea").attributes("disabled")).toBeUndefined();
    await wrapper.get("textarea").setValue("继续输入的第二版");
    const first = JSON.parse(String(mutations()[0][1]?.body)) as Annotation;
    release({ annotation: first, revision: "first-written" }); await flushPromises();
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("继续输入的第二版");
    expect(mutations()).toHaveLength(2);
    expect(mutations()[1][1]?.headers).toEqual({ "If-Match": '\"first-written\"' });
    expect(apiRecords[0].annotation.body).toBe("继续输入的第二版");
    expect(reader(wrapper).hasPendingEdits).toBe(false);
  });

  it("新建请求响应丢失时按固定 UUID 核查，避免创建重复批注", async () => {
    const wrapper = await open(); await selectSource(wrapper);
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (options?.method === "POST") { await mockApi(url, options); throw new Error("响应丢失"); }
      return await mockApi(url, options);
    });
    await button(wrapper, "添加批注");
    expect(mutations("POST")).toHaveLength(1);
    expect(apiRecords).toHaveLength(1);
    expect(vi.mocked(request).mock.calls.some(([url]) => url === `/api/annotations/${apiRecords[0].annotation.id}`)).toBe(true);
    await wrapper.get("textarea").setValue("恢复后的评论"); await advance(500);
    expect(apiRecords).toHaveLength(1);
    expect(apiRecords[0].annotation.body).toBe("恢复后的评论");
  });

  it("旧来源允许编辑评论，重新定位自动写入当前来源，取消仅结束锚点选择", async () => {
    const old = originalAnnotation(); old.source.sha256 = "b".repeat(64); old.bundle_revision = "old-revision";
    apiRecords = [{ annotation: old, revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("保留旧锚点"); await advance(500);
    expect(apiRecords[0].annotation.source.sha256).toBe("b".repeat(64));
    await button(wrapper, "重新绑定");
    await wrapper.get("textarea").setValue("重新定位时修改评论");
    await button(wrapper, "取消重新定位"); await advance(500);
    expect(apiRecords[0].annotation.body).toBe("重新定位时修改评论");
    expect(apiRecords[0].annotation.source.sha256).toBe("b".repeat(64));
    await button(wrapper, "重新绑定"); await selectSource(wrapper); await advance(500);
    expect(apiRecords[0].annotation).toMatchObject({ bundle_revision: paper.bundle_revision, source: { sha256: "a".repeat(64) } });
    expect(apiRecords[0].annotation.targets[0].exact).toBe("source paragraph");
  });

  it("完成与切换论文前提交改动，不在浏览器存储编辑内容", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("完成时立即写入"); await button(wrapper, "完成");
    expect(apiRecords[0].annotation.body).toBe("完成时立即写入");
    expect(wrapper.find("textarea").exists()).toBe(false);
    await button(wrapper, "编辑"); await wrapper.get("textarea").setValue("切换前立即写入");
    await wrapper.setProps({ paperId: "paper-two" }); await flushPromises();
    expect(apiRecords[0].annotation.body).toBe("切换前立即写入");
    expect(wrapper.find("textarea").exists()).toBe(false);
    expect(localStorage.getItem("knowledge-annotation-draft:paper-one")).toBeNull();
  });

  it("轮询外部变化只暂停冲突批注，确认合并后自动续写", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑"); await wrapper.get("textarea").setValue("网页编辑");
    apiRecords[0] = { annotation: { ...originalAnnotation(), body: "磁盘编辑" }, revision: "disk-version" };
    const other = { ...originalAnnotation(), id: "another", body: "其他程序新建的批注" };
    apiRecords.push({ annotation: other, revision: "another-version" });
    await reader(wrapper).synchronize(); await flushPromises();
    expect(wrapper.get(".annotation-conflict").text()).toContain("磁盘编辑");
    expect(wrapper.text()).toContain("其他程序新建的批注");
    await advance(1000); expect(mutations()).toHaveLength(0);
    expect(await reader(wrapper).flushPendingEdits()).toBe(false);
    await wrapper.get("textarea").setValue("手动合并的内容"); await button(wrapper, "确认合并");
    expect(mutations()[0][1]?.headers).toEqual({ "If-Match": '\"disk-version\"' });
    expect(apiRecords[0].annotation.body).toBe("其他程序新建的批注");
    expect(apiRecords.find((item) => item.annotation.id === originalAnnotation().id)?.annotation.body).toBe("手动合并的内容");
  });

  it("外部删除后保留网页编辑并停止写入，不重新创建文件", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑"); await wrapper.get("textarea").setValue("删除前未写入");
    apiRecords = [];
    await reader(wrapper).synchronize(); await flushPromises(); await advance(2000);
    expect(wrapper.get(".annotation-conflict").text()).toContain("批注文件已删除");
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("删除前未写入");
    expect(mutations()).toHaveLength(0); expect(mutations("POST")).toHaveLength(0);
    await button(wrapper, "采用磁盘版本"); expect(reader(wrapper).hasPendingEdits).toBe(false);
  });

  it("同步正文和批注保留阅读模式，隐藏时暂停、聚焦后刷新", async () => {
    const wrapper = await open(); await button(wrapper, "英文");
    apiPaper.bundle_revision = "next-bundle";
    apiPaper.document.blocks[0].source = "Updated source paragraph.";
    apiRecords = [{ annotation: originalAnnotation(), revision: "external-revision" }];
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    await advance(1500); expect(wrapper.text()).not.toContain("Updated source paragraph.");
    Object.defineProperty(document, "hidden", { configurable: true, value: false });
    window.dispatchEvent(new Event("focus")); await flushPromises();
    expect(wrapper.get(".paper-article").classes()).toContain("mode-en");
    expect(wrapper.text()).toContain("Updated source paragraph.");
    expect(wrapper.text()).toContain("已有评论");
  });
  it("加入笔记前提交刚输入的评论，发出的摘录使用最新内容", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("刚输入还未触发防抖的评论");
    await button(wrapper, "加入笔记 ↗");
    expect(mutations()).toHaveLength(1);
    expect(wrapper.emitted("insertNote")?.[0][0]).toContain("刚输入还未触发防抖的评论");
  });

  it("同步读取失败可见，恢复同步只清除同步错误", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (options?.method === "PUT") throw new Error("磁盘写入失败");
      if (url.includes("/api/annotations?")) throw new Error("外部 JSON 格式错误");
      return await mockApi(url, options);
    });
    await wrapper.get("textarea").setValue("仍在网页中的评论");
    expect(await reader(wrapper).flushPendingEdits()).toBe(false);
    await reader(wrapper).synchronize(); await flushPromises();
    expect(wrapper.text()).toContain("批注同步失败：外部 JSON 格式错误");
    vi.mocked(request).mockImplementation(mockApi as typeof request);
    await reader(wrapper).synchronize(); await flushPromises();
    expect(wrapper.text()).not.toContain("批注同步失败");
    expect(wrapper.text()).toContain("磁盘写入失败");
  });

  it("合并只修改评论时采用磁盘上的新锚点和来源", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("网页新评论");
    const remote = originalAnnotation();
    remote.targets[0] = { ...remote.targets[0], exact: "source paragraph", start: 2, end: 18 };
    remote.bundle_revision = "externally-rebound";
    apiRecords = [{ annotation: remote, revision: "rebound-version" }];
    await reader(wrapper).synchronize(); await flushPromises(); await button(wrapper, "确认合并");
    expect(apiRecords[0].annotation.body).toBe("网页新评论");
    expect(apiRecords[0].annotation.targets).toEqual(remote.targets);
    expect(apiRecords[0].annotation.bundle_revision).toBe("externally-rebound");
  });

  it("bundle更新时暂停待写入内容，确认正文后仅评论修改可保留旧锚点写入", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("保留原锚点的评论");
    apiPaper.bundle_revision = "updated-bundle";
    apiPaper.document.blocks[0].source = "完全更新后的正文";
    await reader(wrapper).synchronize(); await flushPromises();
    expect(reader(wrapper).hasPendingEdits).toBe(true);
    expect(await reader(wrapper).flushPendingEdits()).toBe(false);
    await advance(500); expect(mutations()).toHaveLength(0);
    await button(wrapper, "查看更新后的正文"); await advance(500);
    expect(apiRecords[0].annotation.body).toBe("保留原锚点的评论");
    expect(apiRecords[0].annotation.bundle_revision).toBe(paper.bundle_revision);
  });

  it("新建请求未成功且bundle变化后要求重新定位，不用旧目标自动提交", async () => {
    const wrapper = await open(); await selectSource(wrapper);
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (options?.method === "POST") throw new Error("网络中断");
      return await mockApi(url, options);
    });
    await button(wrapper, "添加批注");
    apiPaper.bundle_revision = "updated-bundle";
    await reader(wrapper).synchronize(); await flushPromises();
    await button(wrapper, "查看更新后的正文");
    expect(wrapper.text()).toContain("请重新选择批注位置");
    vi.mocked(request).mockImplementation(mockApi as typeof request);
    await advance(1000); expect(mutations("POST")).toHaveLength(1);
    await selectSource(wrapper); await advance(500);
    expect(apiRecords[0].annotation.bundle_revision).toBe("updated-bundle");
  });

  it("切换论文写入失败时同步仍绑定正在显示的论文", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑"); await wrapper.get("textarea").setValue("无法提交的评论");
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (options?.method === "PUT") throw new Error("网络中断");
      return await mockApi(url, options);
    });
    await wrapper.setProps({ paperId: "paper-two" }); await flushPromises();
    vi.mocked(request).mockClear();
    await reader(wrapper).synchronize(); await flushPromises();
    expect(vi.mocked(request).mock.calls.some(([url]) => url.includes("paper-two"))).toBe(false);
    expect(vi.mocked(request).mock.calls.some(([url]) => url.includes("paper-one"))).toBe(true);
  });

  it("删除期间禁用编辑并等待删除结束后才允许离开，没有并行写入", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    let release!: () => void;
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (options?.method === "DELETE") return await new Promise<void>((resolve) => { release = resolve; });
      return await mockApi(url, options);
    });
    await button(wrapper, "删除"); await button(wrapper, "确认删除");
    expect(wrapper.get("textarea").attributes("disabled")).toBeDefined();
    expect(wrapper.get('input[value="green"]').attributes("disabled")).toBeDefined();
    let completed = false;
    const navigation = reader(wrapper).flushPendingEdits().then((ok) => { completed = ok; });
    await advance(1000);
    expect(completed).toBe(false);
    expect(mutations()).toHaveLength(0);
    release(); await navigation; await flushPromises();
    expect(completed).toBe(true);
    expect(wrapper.find("textarea").exists()).toBe(false);
    expect(reader(wrapper).hasPendingEdits).toBe(false);
  });

  it("本地补入和移除源PDF后自动更新原PDF视图的可用性", async () => {
    const wrapper = await open(); await button(wrapper, "原 PDF");
    expect(wrapper.text()).toContain("原 PDF 暂不可用");
    let available = true;
    vi.mocked(request).mockImplementation(async (url, options) => {
      if (url.endsWith("/pdf-status")) return available ? { available: true, sha256: paper.document.source.sha256 } : { available: false, reason: "本地源 PDF 已移除" };
      return await mockApi(url, options);
    });
    await reader(wrapper).synchronize(); await flushPromises();
    expect(wrapper.text()).toContain("PDF 阅读器");
    available = false;
    await advance(1500);
    expect(wrapper.text()).toContain("本地源 PDF 已移除");
    expect(wrapper.text()).not.toContain("PDF 阅读器");
  });

  it("撤回尚未写入的修改后恢复已自动保存状态，不产生无变化写入", async () => {
    apiRecords = [{ annotation: originalAnnotation(), revision: "original-revision" }];
    const wrapper = await open(); await button(wrapper, "编辑");
    await wrapper.get("textarea").setValue("临时改动");
    expect(wrapper.get(".annotation-save-state").text()).toBe("等待自动保存");
    await wrapper.get("textarea").setValue("已有评论");
    expect(wrapper.get(".annotation-save-state").text()).toBe("已自动保存");
    await advance(2500);
    expect(mutations()).toHaveLength(0);
    expect(reader(wrapper).hasPendingEdits).toBe(false);
  });

});
