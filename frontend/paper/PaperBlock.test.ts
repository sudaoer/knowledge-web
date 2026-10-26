import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import PaperBlock from "./PaperBlock.vue";
import { collectRegions, makeTarget, regionVisible, resolveTarget, targetsFromRange } from "./anchors";
import { annotationMarkdown } from "./export";
import type { Annotation, DocumentBlock, PaperBundle, ReaderMode } from "./types";

const block: DocumentBlock = {
  id: "b0037", kind: "algorithm", page: 2, level: 0,
  source: "Algorithm 1\nfor $t=1$ do\n    Update $x_t$\nend for",
  segment_id: "b0037.text", asset: "", caption_source: "", caption_segment_id: "",
  footnote_source: "", footnote_segment_id: "", members: [], layout: "auto", extra: {},
};
const translations = { "b0037.text": "算法 1\n对于 $t=1$ 执行\n    更新 $x_t$\n结束循环" };
function open(mode: ReaderMode = "bilingual", kind = "algorithm") {
  return mount(PaperBlock, { props: {
    block: { ...block, kind }, mode, paperId: "paper", translations,
    media: {}, mediaHashes: {}, annotationCount: 0,
  } });
}

describe("算法块阅读与批注", () => {
  it("双语算法渲染公式和循环缩进，语言切换只展示所选语言", async () => {
    const wrapper = open();
    expect(wrapper.findAll(".katex")).toHaveLength(4);
    expect(wrapper.findAll(".algorithm-line")).toHaveLength(8);
    expect(wrapper.find("pre").exists()).toBe(false);
    const regions = () => collectRegions(wrapper.element as HTMLElement).filter((region) => regionVisible(region.element));
    expect(regions().map((region) => region.language)).toEqual(["zh-CN", "en"]);
    await wrapper.setProps({ mode: "zh-CN" });
    expect(regions().map((region) => region.language)).toEqual(["zh-CN"]);
    await wrapper.get(".block-tools button").trigger("click");
    expect(wrapper.emitted("annotate")?.[0]).toEqual(["b0037", "source", "zh-CN"]);
    await wrapper.setProps({ mode: "en" });
    expect(regions().map((region) => region.language)).toEqual(["en"]);
    wrapper.unmount();
  });

  it("保留算法行边界与公式原子，跨行选择可定位并导出来源链接", () => {
    const wrapper = open("en");
    const root = wrapper.element as HTMLElement;
    const region = collectRegions(root).find((item) => item.language === "en")!;
    expect(region.text).toBe("Algorithm 1 for ⟦t=1⟧ do Update ⟦x_t⟧ end for");
    const lines = region.element.querySelectorAll(".algorithm-line");
    const range = document.createRange();
    range.setStart(lines[0].firstChild!, 0);
    range.setEndAfter(lines[2]);
    const [selected] = targetsFromRange(root, range);
    expect(selected.exact).toBe("Algorithm 1 for ⟦t=1⟧ do Update ⟦x_t⟧");
    expect(resolveTarget(selected, [region], true).status).toBe("attached");
    const target = makeTarget(region, 0, [...region.text].length, "block");
    const bundle = {
      paper_id: "paper", translations: [], document: { metadata: { title: "Paper" }, front_matter_notes: [], endnotes: [] },
    } as unknown as PaperBundle;
    const annotation = { targets: [target], body: "算法批注", id: "annotation" } as Annotation;
    expect(annotationMarkdown(annotation, bundle)).toContain("paper.en.md#block-b0037");
    wrapper.unmount();
  });

  it("普通代码块保持字面文本", () => {
    const wrapper = open("zh-CN", "code");
    expect(wrapper.get("pre code").text()).toBe(block.source);
    expect(wrapper.find(".katex").exists()).toBe(false);
    expect(wrapper.find(".algorithm-line").exists()).toBe(false);
    wrapper.unmount();
  });
});
