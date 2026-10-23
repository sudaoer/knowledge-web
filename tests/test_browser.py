from __future__ import annotations

import hashlib
import re
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest
import uvicorn
from fastapi import HTTPException
from playwright.sync_api import Browser, Page, expect, sync_playwright

from knowledge_web.config import AppConfig
from knowledge_web.paper_models import PaperBundle, SourceReference
from knowledge_web.papers import PaperStore
from knowledge_web.server import create_app
from test_papers import publish_bundle, write_bundle_fixture

pytestmark = pytest.mark.browser


@dataclass
class BrowserScenario:
    root: Path
    url: str
    directory: Path
    bundle: PaperBundle


@pytest.fixture
def browser_scenario(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[BrowserScenario]:
    static_index = Path(__file__).parents[1] / "knowledge_web" / "static" / "index.html"
    assert static_index.is_file(), "浏览器验收前请先执行 pnpm build"
    root = tmp_path / "knowledge"
    (root / "notes" / "papers").mkdir(parents=True)
    (root / "templates").mkdir()
    (root / "README.md").write_text(
        "# 学习仓库\n\n[阅读笔记目录](notes/)\n\n[阅读笔记](notes/papers/reading.md)\n",
        encoding="utf-8",
    )
    (root / "notes" / "papers" / "reading.md").write_text(
        "---\n标题: 阅读笔记\n标签: [测试, 论文]\n---\n# 阅读笔记\n\n这是浏览器验收的原始笔记。\n",
        encoding="utf-8",
    )
    (root / "templates" / "concept-note.md").write_text(
        "---\n标题: 概念模板\n创建日期: \"\"\n---\n# 概念模板\n\n## 相关证据\n\n保留模板正文。\n",
        encoding="utf-8",
    )
    (root / "templates" / "paper-note.md").write_text(
        "---\n标题: 论文笔记模板\n论文标识: \"\"\n---\n# 论文笔记模板\n\n## 摘录\n",
        encoding="utf-8",
    )
    directory, bundle = write_bundle_fixture(root)

    def unavailable_pdf(_source: SourceReference) -> Path:
        raise HTTPException(404, "Zotero 附件尚未下载到本机")

    monkeypatch.setattr(PaperStore, "_zotero_pdf", staticmethod(unavailable_pdf))
    config = AppConfig(root, tmp_path / "state")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(config), log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    try:
        assert server.started, "临时浏览器验收服务未能启动"
        yield BrowserScenario(root, f"http://127.0.0.1:{port}", directory, bundle)
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
        assert not thread.is_alive(), "临时浏览器验收服务未能退出"


@pytest.fixture(scope="session")
def chromium_browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def browser_page(chromium_browser: Browser, request: pytest.FixtureRequest) -> Iterator[Page]:
    context = chromium_browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    page = context.new_page()
    page.set_default_timeout(10_000)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        yield page
    finally:
        item = cast(pytest.Item, getattr(request, "node"))
        screenshot_name = re.sub(r"[^a-zA-Z0-9_-]", "-", item.name)
        page.screenshot(path=f"/tmp/knowledge-web-{screenshot_name}.png", full_page=True)
        context.close()
    assert not errors, f"浏览器出现未处理异常：{errors}"


def assert_no_horizontal_overflow(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "页面超出视口宽度"
    assert page.evaluate(
        """() => [...document.querySelectorAll('.main-stage, .workspace-topbar, .paper-stage')]
            .every(element => element.getBoundingClientRect().right <= window.innerWidth + 1)"""
    ), "主内容区域超出视口宽度"


def save_document(page: Page) -> None:
    with page.expect_response(lambda response: "/api/documents?" in response.url and response.request.method == "PUT") as saved:
        page.get_by_label("Markdown 源码", exact=True).press("Control+s")
    assert saved.value.status == 200
    expect(page.locator(".save-state")).to_have_text("已保存")


def select_paper_text(page: Page, language: str, exact: str, block_id: str = "b0001") -> None:
    region = page.locator(
        f"[data-anchor-region][data-block-id='{block_id}'][data-field='source'][data-language='{language}']"
    )
    expect(region).to_be_visible()
    region.scroll_into_view_if_needed()
    region.evaluate(
        """(element, exact) => {
            const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                const text = walker.currentNode.textContent || '';
                const start = text.indexOf(exact);
                if (start < 0) continue;
                const range = document.createRange();
                range.setStart(walker.currentNode, start);
                range.setEnd(walker.currentNode, start + exact.length);
                const selection = window.getSelection();
                selection.removeAllRanges();
                selection.addRange(range);
                element.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
                return;
            }
            throw new Error('未找到用于批注的可选文字：' + exact);
        }""",
        exact,
    )


def test_document_read_directory_edit_draft_and_search(browser_scenario: BrowserScenario, browser_page: Page) -> None:
    scenario, page = browser_scenario, browser_page
    note = scenario.root / "notes" / "papers" / "reading.md"
    original = note.read_bytes()
    page.goto(scenario.url)
    expect(page.get_by_role("heading", name="知识工作台", exact=True)).to_be_visible()
    page.locator("summary").filter(has_text="论文笔记").click()
    expect(page.locator(".tree-file[title='notes/papers/reading.md']")).to_be_visible()
    assert_no_horizontal_overflow(page)
    page.screenshot(path="/tmp/knowledge-web-home-1440.png", full_page=True)

    page.get_by_role("button", name="知识库说明", exact=True).click()
    expect(page.locator(".markdown-document")).to_contain_text("学习仓库")
    page.get_by_role("link", name="阅读笔记目录", exact=True).click()
    expect(page.locator(".directory-view")).to_be_visible()
    page.locator(".directory-list").get_by_role("button", name="papers", exact=True).click()
    page.locator(".directory-list").get_by_role("button", name="reading.md", exact=True).click()
    expect(page.locator(".markdown-document")).to_contain_text("这是浏览器验收的原始笔记。")
    assert note.read_bytes() == original
    page.get_by_role("button", name="编辑", exact=True).click()
    editor = page.get_by_label("Markdown 源码", exact=True)
    editor.click()
    editor.press("Control+End")
    page.keyboard.insert_text("\n已保存的研究结论。\n")
    expect(page.locator(".markdown-document")).to_contain_text("已保存的研究结论。")
    save_document(page)
    saved_content = note.read_text(encoding="utf-8")
    assert saved_content.startswith(original.decode())
    assert "已保存的研究结论。" in saved_content

    editor.press("Control+End")
    page.keyboard.insert_text("\n只在浏览器中的草稿。\n")
    expect(page.locator(".save-state")).to_have_text("草稿未保存")
    assert note.read_text(encoding="utf-8") == saved_content
    page.reload()
    expect(page.locator(".draft-banner")).to_contain_text("已恢复此浏览器中尚未保存的草稿")
    expect(page.get_by_label("Markdown 源码", exact=True)).to_contain_text("只在浏览器中的草稿。")
    assert note.read_text(encoding="utf-8") == saved_content
    page.set_viewport_size({"width": 1024, "height": 768})
    assert_no_horizontal_overflow(page)
    page.screenshot(path="/tmp/knowledge-web-editor-1024.png", full_page=True)
    save_document(page)

    page.locator(".search-trigger").click()
    page.get_by_role("textbox", name="搜索知识、论文与批注", exact=True).fill("研究结论")
    result = page.locator(".search-result").filter(has_text="阅读笔记")
    expect(result).to_be_visible()
    result.click()
    expect(page.locator(".markdown-document")).to_contain_text("已保存的研究结论。")


def test_template_creation_and_external_save_conflict(browser_scenario: BrowserScenario, browser_page: Page) -> None:
    scenario, page = browser_scenario, browser_page
    page.goto(scenario.url)
    page.get_by_role("button", name="写一条笔记", exact=True).click()
    dialog = page.get_by_role("dialog", name="写一条新知识")
    dialog.get_by_label("条目标题", exact=True).fill("浏览器创建的概念")
    dialog.get_by_label("文件路径", exact=False).fill("knowledge/concepts/browser-note.md")
    dialog.get_by_role("button", name="创建并编辑", exact=True).click()
    editor = page.get_by_label("Markdown 源码", exact=True)
    expect(editor).to_contain_text("浏览器创建的概念")
    note = scenario.root / "knowledge" / "concepts" / "browser-note.md"
    created = note.read_text(encoding="utf-8")
    assert '标题: "浏览器创建的概念"' in created
    assert "## 相关证据" in created and "保留模板正文。" in created

    editor.click()
    editor.press("Control+End")
    page.keyboard.insert_text("\n浏览器中待合并的内容。\n")
    note.write_text(created + "\n外部编辑器的修改。\n", encoding="utf-8")
    editor.press("Control+s")
    conflict = page.get_by_role("dialog", name="文件已有新的修改")
    expect(conflict).to_be_visible()
    expect(conflict.locator(".conflict-columns pre")).to_contain_text("外部编辑器的修改。")
    merged_editor = conflict.get_by_label("合并后的草稿", exact=True)
    expect(merged_editor).to_contain_text("浏览器中待合并的内容。")
    merged_editor.click()
    merged_editor.press("Control+End")
    page.keyboard.insert_text("\n外部编辑器的修改。\n")
    conflict.get_by_role("button", name="已核对，采用当前版本", exact=True).click()
    save_document(page)
    merged = note.read_text(encoding="utf-8")
    assert "浏览器中待合并的内容。" in merged and "外部编辑器的修改。" in merged


def save_paper_annotation(page: Page, method: str = "POST") -> None:
    with page.expect_response(lambda response: "/api/annotations" in response.url and response.request.method == method) as saved:
        page.get_by_role("button", name="保存批注", exact=True).click()
    assert saved.value.status in {200, 201}, saved.value.text()
    expect(page.locator(".panel-message")).to_have_text("批注已保存。")


@pytest.mark.parametrize("language,exact", [("zh-CN", "示例文字"), ("en", "Example text")])
def test_annotation_roundtrip_edit_export_delete(
    browser_scenario: BrowserScenario, browser_page: Page, language: str, exact: str,
) -> None:
    scenario, page = browser_scenario, browser_page
    source_hashes = {
        path.relative_to(scenario.directory): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in scenario.directory.rglob("*") if path.is_file()
    }
    page.goto(f"{scenario.url}/?paper={scenario.bundle.paper_id}&lang={language}")
    select_paper_text(page, language, exact)
    expect(page.locator(".annotation-draft blockquote")).to_have_text(exact)
    page.get_by_label("评论", exact=True).fill("需要复核实验的比较条件。")
    save_paper_annotation(page)
    card = page.locator(".annotation-card")
    expect(card).to_have_count(1)
    expect(card.locator(".annotation-body")).to_have_text("需要复核实验的比较条件。")
    expect(page.locator(".highlight-layer span").first).to_be_visible()
    annotation_id = card.get_attribute("data-annotation-id")
    assert annotation_id
    annotation_file = scenario.root / "annotations" / f"{annotation_id}.json"
    assert annotation_file.is_file()

    page.reload()
    expect(card.locator("blockquote")).to_have_text(exact)
    expect(page.locator(".highlight-layer span").first).to_be_visible()
    card.get_by_role("button", name="编辑", exact=True).click()
    page.get_by_label("评论", exact=True).fill("已核对标签和数据划分。")
    page.get_by_label("绿色", exact=True).check()
    save_paper_annotation(page, "PUT")
    expect(card.locator(".annotation-body")).to_have_text("已核对标签和数据划分。")
    expect(page.locator(".highlight-layer .highlight-green").first).to_be_visible()
    page.get_by_role("button", name="英文" if language == "zh-CN" else "中文", exact=True).click()
    expect(page.locator(".highlight-layer span")).to_have_count(0)
    card.locator(".quote-button").click()
    expect(page.locator(".highlight-layer .highlight-green").first).to_be_visible()
    page.screenshot(path=f"/tmp/knowledge-web-paper-{language}-1440.png", full_page=True)
    page.set_viewport_size({"width": 1024, "height": 768})
    assert_no_horizontal_overflow(page)
    page.screenshot(path=f"/tmp/knowledge-web-paper-{language}-1024.png", full_page=True)

    destination = scenario.root / "notes" / "papers" / "reading.md"
    before_insert = destination.read_text(encoding="utf-8")
    card.get_by_role("button", name="加入笔记 ↗", exact=True).click()
    dialog = page.get_by_role("dialog", name="将摘录加入笔记")
    dialog.get_by_label("目标笔记", exact=False).select_option("notes/papers/reading.md")
    dialog.get_by_role("button", name="加入草稿", exact=True).click()
    expect(page.get_by_label("Markdown 源码", exact=True)).to_contain_text("已核对标签和数据划分。")
    assert destination.read_text(encoding="utf-8") == before_insert
    save_document(page)
    saved = destination.read_text(encoding="utf-8")
    assert f"../../library/papers/{scenario.bundle.paper_id}/paper.{language}.md#block-b0001" in saved
    assert f"../../annotations/{annotation_id}.json" in saved
    assert f"> {exact}" in saved
    page.get_by_role("button", name="阅读", exact=True).click()
    page.locator(".markdown-document").get_by_role(
        "link", name=f"示例论文 · {'中文' if language == 'zh-CN' else '原文'}", exact=True,
    ).click()
    expect(page.locator(".paper-reader")).to_be_visible()
    expect(card.locator("blockquote")).to_have_text(exact)
    expect(page.locator(".highlight-layer span").first).to_be_visible()
    assert "#block-b0001" in page.url

    card.get_by_role("button", name="删除", exact=True).click()
    card.get_by_role("button", name="确认删除", exact=True).click()
    expect(card).to_have_count(0)
    expect(page.locator(".highlight-layer span")).to_have_count(0)
    assert not annotation_file.exists()
    page.get_by_role("button", name="原 PDF", exact=True).click()
    expect(page.get_by_role("heading", name="原 PDF 暂不可用", exact=True)).to_be_visible()
    expect(page.locator(".pdf-pane")).to_contain_text("Zotero 附件尚未下载到本机")
    assert_no_horizontal_overflow(page)
    page.get_by_role("button", name="继续阅读正文", exact=True).click()
    expect(page.locator(".paper-article")).to_be_visible()
    assert {
        path.relative_to(scenario.directory): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in scenario.directory.rglob("*") if path.is_file()
    } == source_hashes


def test_changed_translation_requires_rebinding(browser_scenario: BrowserScenario, browser_page: Page) -> None:
    scenario, page = browser_scenario, browser_page
    page.goto(f"{scenario.url}/?paper={scenario.bundle.paper_id}&lang=zh-CN")
    select_paper_text(page, "zh-CN", "示例文字")
    page.get_by_label("评论", exact=True).fill("保留原摘录，等待核对新版。")
    save_paper_annotation(page)
    card = page.locator(".annotation-card")
    expect(card).to_have_count(1)
    annotation_id = card.get_attribute("data-annotation-id")
    assert annotation_id

    scenario.bundle.translations[1].target = "包含 URL https://example.org/ 和公式 $x$ 的修订说明。"
    publish_bundle(scenario.directory, scenario.bundle)
    page.reload()
    expect(card.locator(".orphan-label")).to_have_text("需要重新定位")
    expect(card.locator("blockquote")).to_have_text("示例文字")
    expect(card.locator(".annotation-body")).to_have_text("保留原摘录，等待核对新版。")
    expect(page.locator(".highlight-layer span")).to_have_count(0)
    expect(card.get_by_role("button", name="加入笔记 ↗", exact=True)).to_be_disabled()
    card.get_by_role("button", name="重新绑定", exact=True).click()
    select_paper_text(page, "zh-CN", "修订说明")
    save_paper_annotation(page, "PUT")
    expect(card.locator(".orphan-label")).to_have_count(0)
    expect(card.locator("blockquote")).to_have_text("修订说明")
    expect(page.locator(".highlight-layer span").first).to_be_visible()
    assert card.get_attribute("data-annotation-id") == annotation_id
    page.reload()
    expect(card.locator("blockquote")).to_have_text("修订说明")
    expect(page.locator(".highlight-layer span").first).to_be_visible()
