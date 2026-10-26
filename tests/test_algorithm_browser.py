from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from knowledge_web.paper_models import BundleTranslation, DocumentBlock, Segment
from test_browser import (
    BrowserScenario,
    assert_no_horizontal_overflow,
    browser_page as browser_page,
    browser_scenario as browser_scenario,
    save_paper_annotation,
)
from test_papers import publish_bundle

pytestmark = pytest.mark.browser


@pytest.fixture
def chromium_browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.mark.parametrize("width", [1440, 1024])
def test_algorithm_formulas_languages_and_annotations(
    browser_scenario: BrowserScenario, browser_page: Page, width: int,
) -> None:
    scenario, page = browser_scenario, browser_page
    source = (
        "Algorithm 1 Iterative self-training.\n"
        "for $t=1,2,\\ldots,K$ do\n"
        "    Update $\\widehat{\\beta}_t \\leftarrow "
        "(X_t^\\top X_t+n_t\\lambda_t I)^+X_t^\\top Y_t$.\n"
        "end for"
    )
    target = source.replace("Algorithm 1 Iterative self-training.", "算法 1：迭代自训练。")
    target = target.replace("for ", "对于 ").replace(" do", " 执行")
    target = target.replace("Update ", "更新 ").replace("end for", "结束循环")
    digest = hashlib.sha256(source.encode()).hexdigest()
    segment = Segment(id="b0037.text", role="algorithm", source=source, source_hash=digest)
    scenario.bundle.document.blocks.append(DocumentBlock(
        id="b0037", kind="algorithm", page=2, source=source, segment_id=segment.id,
    ))
    scenario.bundle.document.segments.append(segment)
    scenario.bundle.translations.append(BundleTranslation(
        id=segment.id, source_hash=digest, target=target,
    ))
    publish_bundle(scenario.directory, scenario.bundle)
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto(f"{scenario.url}/?paper={scenario.bundle.paper_id}&lang=zh-CN#block-b0037")
    block = page.locator("#block-b0037")
    chinese = block.locator("[data-language='zh-CN']")
    english = block.locator("[data-language='en']")
    expect(chinese).to_be_visible()
    expect(english).to_be_hidden()
    expect(chinese.locator(".katex")).to_have_count(2)
    expect(block.locator(".katex-error, pre, code")).to_have_count(0)
    assert chinese.locator(".algorithm-line").nth(2).evaluate(
        "element => parseFloat(getComputedStyle(element).paddingInlineStart)",
    ) > 0
    assert_no_horizontal_overflow(page)
    block.get_by_role("button", name="整块批注", exact=True).click()
    expect(page.locator(".annotation-draft blockquote")).to_contain_text("算法 1：迭代自训练。")
    page.get_by_label("评论", exact=True).fill("核对算法更新公式。")
    save_paper_annotation(page)
    card = page.locator(".annotation-card")
    expect(card).to_have_count(1)
    annotation_id = card.get_attribute("data-annotation-id")
    assert annotation_id
    annotation = json.loads((scenario.root / "annotations" / f"{annotation_id}.json").read_text())
    assert annotation["targets"][0]["kind"] == "block"
    assert annotation["targets"][0]["language"] == "zh-CN"
    assert "⟦" in annotation["targets"][0]["exact"]
    page.get_by_role("button", name="英文", exact=True).click()
    expect(english).to_be_visible()
    expect(chinese).to_be_hidden()
    expect(english.locator(".katex")).to_have_count(2)
    page.get_by_role("button", name="双语", exact=True).click()
    expect(chinese).to_be_visible()
    expect(english).to_be_visible()
    page.reload()
    expect(card.locator(".annotation-body")).to_have_text("核对算法更新公式。")
    assert_no_horizontal_overflow(page)
