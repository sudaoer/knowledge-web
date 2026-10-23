import { beforeEach, describe, expect, it } from "vitest";
import { collectRegions, contentHash, makeTarget, project, rangeForTarget, regionFromElement, resolveAnnotation, resolveTarget, targetsFromRange, uuid } from "./anchors";
import { renderRich } from "./rendering";
import type { Annotation, Language, SourceIdentity, TargetField } from "./types";

const source: SourceIdentity = { library_prefix: "users/1", item_key: "ABCDEF01", attachment_key: "ABCDEF02", sha256: "a".repeat(64) };
let root: HTMLElement;
beforeEach(() => { document.body.replaceChildren(); root = document.createElement("article"); document.body.append(root); });
function region(html: string, id = "b0001", language: Language = "en", field: TargetField = "source") {
  const element = document.createElement("div");
  Object.assign(element.dataset, { anchorRegion: "", blockId: id, language, field });
  element.innerHTML = html;
  root.append(element);
  return regionFromElement(element);
}

describe("批注文本投影", () => {
  it("使用标准 SHA-256 并在无安全上下文依赖的情况下生成 UUID", () => {
    expect(contentHash("abc")).toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    expect(uuid()).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
  });

  it("合并空白、保留表格单元格边界、排除控件及隐藏语言", () => {
    const item = region('<p>  第一\n  段 <button>保存</button><span hidden>隐藏</span><span aria-hidden="true">辅助</span>文字 </p><table><tr><td>甲</td><td>乙</td></tr></table><div style="display:none">译文</div><i data-anchor-ignore>页码</i>');
    expect(item.text).toBe("第一 段 文字 甲 乙");
  });

  it("emoji 使用 Unicode 码点，映射回 DOM 时使用正确的 UTF-16 范围", () => {
    const item = region("甲😀乙𝄞丙", "b0001", "zh-CN");
    const node = item.element.firstChild!;
    const range = document.createRange();
    range.setStart(node, 1); range.setEnd(node, 6);
    const [target] = targetsFromRange(root, range);
    expect(target).toMatchObject({ start: 1, end: 4, exact: "😀乙𝄞", prefix: "甲", suffix: "丙" });
    expect(rangeForTarget(item, target)?.toString()).toBe("😀乙𝄞");
  });

  it("跨块选区保存多个同语言目标，隐藏译文不进入摘录", () => {
    const first = region("First paragraph.", "b0001");
    const hidden = region("第一段译文", "b0001", "zh-CN"); hidden.element.style.display = "none";
    const second = region("Second paragraph.", "b0002");
    const range = document.createRange(); range.setStart(first.element.firstChild!, 6); range.setEnd(second.element.firstChild!, 6);
    const targets = targetsFromRange(root, range);
    expect(targets.map((item) => [item.block_id, item.exact])).toEqual([["b0001", "paragraph."], ["b0002", "Second"]]);
    expect(targets.map((item) => item.language)).toEqual(["en", "en"]);
  });

  it("拒绝把不同语言的选区合成一个文本目标", () => {
    const first = region("Source", "b0001"); const second = region("译文", "b0001", "zh-CN");
    const range = document.createRange(); range.setStart(first.element.firstChild!, 1); range.setEnd(second.element.firstChild!, 1);
    expect(() => targetsFromRange(root, range)).toThrow("同一种语言");
  });

  it("公式作为整体投影，忽略 KaTeX 隐藏 MathML 与重复视觉文本", () => {
    const item = region(renderRich("Before $x^2$ after."));
    expect(item.text).toBe("Before ⟦x^2⟧ after.");
    const atom = item.element.querySelector<HTMLElement>("[data-math]")!;
    const visual = atom.querySelector(".katex-html .mord")!.firstChild!;
    const range = document.createRange(); range.setStart(visual, 0); range.setEnd(visual, 1);
    const [target] = targetsFromRange(root, range);
    expect(target.exact).toBe("⟦x^2⟧");
    expect(target.start).toBe(7);
    const restored = rangeForTarget(item, target)!;
    expect(restored.cloneContents().querySelector("[data-math]")).toBeTruthy();
  });

  it("公式临近字符与同段格式变化保持位置稳定", () => {
    const first = region(renderRich("甲😀 $x^2$ **乙**"), "b0001", "zh-CN");
    const second = region(renderRich("甲😀   $x^2$  乙"), "b0002", "zh-CN");
    expect(first.text).toBe(second.text);
    expect(first.hash).toBe(second.hash);
  });
});

describe("批注版本定位", () => {
  it("同版本核对内容哈希与精确摘录，不仅依赖块编号", () => {
    const item = region("One matching passage.");
    const target = makeTarget(item, 4, 12);
    expect(resolveTarget(target, [item], true).status).toBe("attached");
    item.element.textContent = "A completely different paragraph.";
    expect(resolveTarget(target, [regionFromElement(item.element)], true).status).toBe("orphaned");
  });

  it("块编号更改后使用唯一摘录和上下文重新定位", () => {
    const original = region("Before the selected quotation after.");
    const target = makeTarget(original, 11, 29);
    const moved = region("Before the selected quotation after.", "b0099");
    const resolution = resolveTarget(target, [moved], false);
    expect(resolution.status).toBe("relocated");
    expect(resolution.target.block_id).toBe("b0099");
    expect(resolution.target.exact).toBe(target.exact);
  });

  it("存在重复摘录与相同上下文时保持待定位", () => {
    const original = region("repeated quotation");
    const target = makeTarget(original, 0, [...original.text].length);
    const duplicate = region("repeated quotation", "b0002");
    expect(resolveTarget(target, [original, duplicate], false).status).toBe("orphaned");
  });

  it("重叠出现的重复摘录也不能被当作唯一匹配", () => {
    const original = region("aa");
    const target = makeTarget(original, 0, 2);
    expect(resolveTarget(target, [region("aaa", "b0002")], false).status).toBe("orphaned");
  });

  it("不在另一语言或元数据摘要与正文间猜测位置", () => {
    const original = region("shared phrase");
    const target = makeTarget(original, 0, [...original.text].length);
    expect(resolveTarget(target, [region("shared phrase", "b0002", "zh-CN")], false).status).toBe("orphaned");
    expect(resolveTarget(target, [region("shared phrase", "meta.abstract", "en", "meta.abstract")], false).status).toBe("orphaned");
  });

  it("源 PDF 更换时保留摘录，拒绝自动重定位", () => {
    const item = region("The quoted passage.");
    const target = makeTarget(item, 0, [...item.text].length);
    const annotation: Annotation = { schema_version: 1, id: uuid(), paper_id: "paper", bundle_revision: "revision1", source, targets: [target], body: "评论", color: "yellow", created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
    const resolved = resolveAnnotation(annotation, { ...source, sha256: "b".repeat(64) }, "revision1", [item]);
    expect(resolved[0].status).toBe("orphaned");
    expect(resolved[0].target.exact).toBe("The quoted passage.");
  });

  it("整块图像目标纳入媒体身份，图片改变后进入待定位", () => {
    const item = region("Figure 1", "b0001"); item.element.dataset.contentIdentity = "image-sha1";
    const original = regionFromElement(item.element);
    const target = makeTarget(original, 0, [...original.text].length, "block");
    item.element.dataset.contentIdentity = "image-sha2";
    expect(resolveTarget(target, [regionFromElement(item.element)], false).status).toBe("orphaned");
  });

  it("整块公式在内容与语言一致时允许块编号变化", () => {
    const item = region(renderRich("$E=mc^2$"), "b0001");
    const target = makeTarget(item, 0, [...item.text].length, "block");
    const moved = region(renderRich("$E=mc^2$"), "b0088");
    expect(resolveTarget(target, [moved], false)).toMatchObject({ status: "relocated", target: { block_id: "b0088" } });
    expect(collectRegions(root)).toHaveLength(2);
    expect(project(moved.element).text).toBe("⟦E=mc^2⟧");
  });
});
