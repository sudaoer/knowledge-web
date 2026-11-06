from __future__ import annotations

import hashlib
import json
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
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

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


@pytest.fixture
def pdf_browser_scenario(
    browser_scenario: BrowserScenario, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> BrowserScenario:
    content = (
        b"q 0.9 0.95 0.9 rg 20 20 260 320 re f Q\n"
        b"BT /F1 16 Tf 35 280 Td (Knowledge appearance PDF) Tj ET\n"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 360] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream",
    ]
    pdf = bytearray(b"%PDF-1.7\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(),
    )
    path = tmp_path / "appearance.pdf"
    path.write_bytes(pdf)
    source = browser_scenario.bundle.document.source
    source.sha256 = hashlib.sha256(pdf).hexdigest()
    source.original_path = str(path)
    publish_bundle(browser_scenario.directory, browser_scenario.bundle)

    def local_pdf(_source: SourceReference) -> Path:
        return path

    monkeypatch.setattr(PaperStore, "_zotero_pdf", staticmethod(local_pdf))
    return browser_scenario


@pytest.fixture(scope="module")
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


def open_appearance(page: Page) -> Locator:
    page.get_by_role("button", name="个性化", exact=True).click()
    dialog = page.get_by_role("dialog", name="个性化设置", exact=True)
    expect(dialog).to_be_visible()
    return dialog


def assert_highlight_alignment(page: Page, language: str, exact: str) -> None:
    page.wait_for_function(
        """({language, exact}) => {
            const region = document.querySelector(
                `[data-anchor-region][data-block-id='b0001'][data-field='source'][data-language='${language}']`
            );
            if (!region) return false;
            const walker = document.createTreeWalker(region, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                const start = (walker.currentNode.textContent || '').indexOf(exact);
                if (start < 0) continue;
                const range = document.createRange();
                range.setStart(walker.currentNode, start);
                range.setEnd(walker.currentNode, start + exact.length);
                const expected = [...range.getClientRects()].filter(rect => rect.width && rect.height);
                const actual = [...document.querySelectorAll('.highlight-layer span')]
                    .map(element => element.getBoundingClientRect());
                return expected.length > 0 && expected.length === actual.length
                    && expected.every(rect => actual.some(other =>
                        ['left', 'top', 'width', 'height'].every(key => Math.abs(rect[key] - other[key]) <= 1.5)
                    ));
            }
            return false;
        }""",
        arg={"language": language, "exact": exact},
    )


def wait_document_saved(page: Page) -> None:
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


@pytest.mark.parametrize("width,height", [(1440, 900), (1024, 768), (768, 600)])
def test_sidebar_directory_scrolls_independently(
    browser_scenario: BrowserScenario, browser_page: Page, width: int, height: int,
) -> None:
    scenario, page = browser_scenario, browser_page
    for index in range(80):
        (scenario.root / "notes" / f"scroll-{index:03d}.md").write_text(
            f"# 滚动条目 {index:03d}\n", encoding="utf-8",
        )
    page.set_viewport_size({"width": width, "height": height})
    page.goto(scenario.url)
    tree = page.locator(".tree-scroll")
    last_note = tree.locator(".tree-file[title='notes/scroll-079.md']")
    expect(last_note).to_be_attached()
    assert page.locator(".workspace-sidebar").evaluate(
        "element => element.getBoundingClientRect().bottom <= window.innerHeight + 1"
    ), "侧栏超出视口高度"
    assert tree.evaluate("element => element.scrollHeight > element.clientHeight"), "长目录未形成滚动区域"
    expect(last_note).not_to_be_in_viewport()
    tree.hover()
    page.mouse.wheel(0, 10000)
    expect(last_note).to_be_in_viewport()
    assert tree.evaluate("element => element.scrollTop > 0"), "鼠标滚轮未滚动目录"
    assert page.evaluate("window.scrollY === 0"), "目录滚动带动了整个页面"
    expect(page.locator(".brand")).to_be_in_viewport()
    expect(page.locator(".sidebar-footer")).to_be_in_viewport()
    last_note.click()
    expect(page.locator(".markdown-document")).to_contain_text("滚动条目 079")
    assert_no_horizontal_overflow(page)


def test_document_read_directory_autosave_and_search(browser_scenario: BrowserScenario, browser_page: Page) -> None:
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
    wait_document_saved(page)
    saved_content = note.read_text(encoding="utf-8")
    assert saved_content.startswith(original.decode())
    assert "已保存的研究结论。" in saved_content

    editor.press("Control+End")
    page.keyboard.insert_text("\n自动写入的补充内容。\n")
    wait_document_saved(page)
    assert "自动写入的补充内容。" in note.read_text(encoding="utf-8")
    page.reload()
    expect(page.locator(".markdown-document")).to_contain_text("自动写入的补充内容。")
    expect(page.get_by_role("button", name="保存", exact=True)).to_have_count(0)
    page.get_by_role("button", name="编辑", exact=True).click()
    expect(page.get_by_label("Markdown 源码", exact=True)).to_contain_text("自动写入的补充内容。")
    page.set_viewport_size({"width": 1024, "height": 768})
    assert_no_horizontal_overflow(page)
    page.screenshot(path="/tmp/knowledge-web-editor-1024.png", full_page=True)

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
    conflict = page.get_by_role("dialog", name="文件已有新的修改")
    expect(conflict).to_be_visible()
    expect(conflict.locator(".conflict-columns pre")).to_contain_text("外部编辑器的修改。")
    merged_editor = conflict.get_by_label("合并后的内容", exact=True)
    expect(merged_editor).to_contain_text("浏览器中待合并的内容。")
    merged_editor.click()
    merged_editor.press("Control+End")
    page.keyboard.insert_text("\n外部编辑器的修改。\n")
    conflict.get_by_role("button", name="确认合并", exact=True).click()
    wait_document_saved(page)
    merged = note.read_text(encoding="utf-8")
    assert "浏览器中待合并的内容。" in merged and "外部编辑器的修改。" in merged


def wait_annotation_saved(page: Page) -> None:
    expect(page.locator(".annotation-save-state")).to_have_text("已自动保存")


def add_selected_annotation(page: Page) -> None:
    page.get_by_role("button", name="添加批注", exact=True).click()
    expect(page.locator(".annotation-edit")).to_be_visible()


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
    expect(page.locator(".annotation-card")).to_have_count(0)
    add_selected_annotation(page)
    expect(page.locator(".annotation-edit blockquote")).to_have_text(exact)
    page.get_by_label("评论", exact=True).fill("需要复核实验的比较条件。")
    wait_annotation_saved(page)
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
    wait_annotation_saved(page)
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
    card.get_by_role("button", name="加入笔记 ↗", exact=True).click()
    dialog = page.get_by_role("dialog", name="将摘录加入笔记")
    dialog.get_by_label("目标笔记", exact=False).select_option("notes/papers/reading.md")
    dialog.get_by_role("button", name="加入笔记", exact=True).click()
    expect(page.get_by_label("Markdown 源码", exact=True)).to_contain_text("已核对标签和数据划分。")
    wait_document_saved(page)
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
    add_selected_annotation(page)
    page.get_by_label("评论", exact=True).fill("保留原摘录，等待核对新版。")
    wait_annotation_saved(page)
    card = page.locator(".annotation-card")
    expect(card).to_have_count(1)
    annotation_id = card.get_attribute("data-annotation-id")
    assert annotation_id

    scenario.bundle.translations[1].target = "包含 URL https://example.org/ 和公式 $x$ 的修订说明。"
    publish_bundle(scenario.directory, scenario.bundle)
    expect(card.locator(".orphan-label")).to_have_text("需要重新定位")
    expect(card.locator("blockquote")).to_have_text("示例文字")
    expect(card.locator(".annotation-body")).to_have_text("保留原摘录，等待核对新版。")
    expect(page.locator(".highlight-layer span")).to_have_count(0)
    expect(card.get_by_role("button", name="加入笔记 ↗", exact=True)).to_be_disabled()
    card.get_by_role("button", name="重新绑定", exact=True).click()
    select_paper_text(page, "zh-CN", "修订说明")
    wait_annotation_saved(page)
    expect(card.locator(".orphan-label")).to_have_count(0)
    expect(card.locator("blockquote")).to_have_text("修订说明")
    expect(page.locator(".highlight-layer span").first).to_be_visible()
    assert card.get_attribute("data-annotation-id") == annotation_id
    page.reload()
    expect(card.locator("blockquote")).to_have_text("修订说明")
    expect(page.locator(".highlight-layer span").first).to_be_visible()


def test_appearance_preserves_editor_history_and_persists(browser_scenario: BrowserScenario, browser_page: Page) -> None:
    scenario, page = browser_scenario, browser_page
    note = scenario.root / "notes" / "papers" / "reading.md"
    note.write_text(note.read_text(encoding="utf-8") + "\n[验收链接](https://example.org/)\n", encoding="utf-8")
    page.goto(f"{scenario.url}/?doc=notes%2Fpapers%2Freading.md")
    page.get_by_role("button", name="编辑", exact=True).click()
    editor = page.get_by_label("Markdown 源码", exact=True)
    editor.click()
    editor.press("Control+f")
    expect(page.locator(".cm-search")).to_be_visible()
    search_button_font = page.locator(".cm-search .cm-button").first.evaluate("element => getComputedStyle(element).fontSize")
    page.locator(".cm-search [name=close]").click()
    editor.press("Control+End")
    marker = "外观验收内容。"
    page.keyboard.insert_text(f"\n{marker}")
    editor.press("Shift+Home")
    selection = page.evaluate("window.getSelection().toString()")
    assert selection == marker
    navigation_font = page.locator(".main-nav button").first.evaluate("element => getComputedStyle(element).fontSize")
    original_background = page.locator(".main-stage").evaluate("element => getComputedStyle(element).backgroundColor")
    dialog = open_appearance(page)
    dialog.get_by_role("button", name="深色", exact=True).click()
    expect(page.locator(".main-stage")).not_to_have_css("background-color", original_background)
    dark_background = page.locator(".main-stage").evaluate("element => getComputedStyle(element).backgroundColor")
    dialog.get_by_role("button", name="暖纸", exact=True).click()
    expect(page.locator(".main-stage")).not_to_have_css("background-color", dark_background)
    dialog.get_by_role("button", name="浅色", exact=True).click()
    expect(page.locator(".main-stage")).to_have_css("background-color", original_background)
    for label, value in [("背景色", "#f3f0e8"), ("文字色", "#243040"), ("强调色", "#7c3aed")]:
        dialog.get_by_label(f"{label}十六进制", exact=True).fill(value)
        dialog.get_by_label(f"{label}十六进制", exact=True).press("Tab")
        expect(dialog.get_by_label(label, exact=True)).to_have_value(value)
    dialog.get_by_label("阅读字号", exact=True).fill("28")
    dialog.get_by_label("阅读字号", exact=True).press("Tab")
    dialog.get_by_label("源码字号", exact=True).fill("24")
    dialog.get_by_label("源码字号", exact=True).press("Tab")
    dialog.get_by_role("button", name="关闭个性化设置", exact=True).click()

    expect(page.locator(".main-stage")).to_have_css("background-color", "rgb(243, 240, 232)")
    expect(page.locator(".markdown-document")).to_have_css("color", "rgb(36, 48, 64)")
    expect(page.locator(".markdown-document").get_by_role("link", name="验收链接")).to_have_css("color", "rgb(124, 58, 237)")
    expect(page.locator(".markdown-document")).to_have_css("font-size", "28px")
    expect(page.locator(".cm-content")).to_have_css("font-size", "24px")
    expect(page.locator(".main-nav button").first).to_have_css("font-size", navigation_font)
    wait_document_saved(page)
    editor.focus()
    page.wait_for_function("expected => window.getSelection()?.toString() === expected", arg=selection)
    editor.press("Control+z")
    expect(editor).not_to_contain_text(marker)
    editor.press("Control+Shift+z")
    expect(editor).to_contain_text(marker)
    editor.press("Control+f")
    expect(page.locator(".cm-search .cm-button").first).to_have_css("font-size", search_button_font)
    page.locator(".cm-search [name=close]").click()
    wait_document_saved(page)
    assert marker in note.read_text(encoding="utf-8")

    page.reload()
    page.get_by_role("button", name="编辑", exact=True).click()
    expect(editor).to_contain_text(marker)
    expect(page.locator(".markdown-document")).to_have_css("font-size", "28px")
    expect(page.locator(".cm-content")).to_have_css("font-size", "24px")
    expect(page.locator(".main-stage")).to_have_css("background-color", "rgb(243, 240, 232)")
    saved = page.evaluate("JSON.parse(localStorage.getItem('knowledge-appearance:v1'))")
    assert {key: saved[key] for key in ["background", "foreground", "accent", "readingFontSize", "editorFontSize"]} == {
        "background": "#f3f0e8", "foreground": "#243040", "accent": "#7c3aed", "readingFontSize": 28, "editorFontSize": 24,
    }
    page.set_viewport_size({"width": 1024, "height": 768})
    assert_no_horizontal_overflow(page)
    expect(page.locator(".main-nav button").first).to_have_css("font-size", navigation_font)
    dialog = open_appearance(page)
    expect(dialog.get_by_label("阅读字号", exact=True)).to_have_value("28")
    expect(dialog.get_by_label("源码字号", exact=True)).to_have_value("24")
    assert dialog.evaluate(
        """element => {
            const rect = element.getBoundingClientRect();
            return rect.left >= 0 && rect.right <= innerWidth && rect.top >= 0 && rect.bottom <= innerHeight
                && element.scrollWidth <= element.clientWidth;
        }""",
    ), "个性化设置超出 1024px 视口"
    page.screenshot(path="/tmp/knowledge-web-appearance-editor-1024.png", full_page=True)
    dialog.get_by_role("button", name="恢复默认", exact=True).click()
    expect(dialog.get_by_label("阅读字号", exact=True)).to_have_value("17")
    expect(dialog.get_by_label("源码字号", exact=True)).to_have_value("13")
    dialog.get_by_role("button", name="关闭个性化设置", exact=True).click()
    expect(editor).to_contain_text(marker)
    expect(page.locator(".markdown-document")).to_have_css("font-size", "17px")
    expect(page.locator(".cm-content")).to_have_css("font-size", "13px")
    assert marker in note.read_text(encoding="utf-8")


def test_appearance_reflows_paper_highlights_and_ignores_legacy_size(
    browser_scenario: BrowserScenario, browser_page: Page,
) -> None:
    scenario, page = browser_scenario, browser_page
    source = scenario.bundle.document.source
    position_key = f"knowledge-reading:{source.library_prefix}:{source.item_key}:{source.attachment_key}"
    page.goto(scenario.url)
    page.evaluate(
        """key => {
            localStorage.setItem(key, JSON.stringify({mode: 'zh-CN', view: 'html', fontSize: 15}));
            localStorage.setItem('knowledge-appearance:v1', JSON.stringify({
                theme: 'light', background: '#fffefa', foreground: '#293c31', accent: '#315b46',
                readingFontSize: 20, editorFontSize: 13,
            }));
        }""",
        position_key,
    )
    page.goto(f"{scenario.url}/?paper={scenario.bundle.paper_id}&lang=zh-CN")
    expect(page.locator(".paper-article")).to_have_css("font-size", "20px")
    select_paper_text(page, "zh-CN", "示例文字")
    add_selected_annotation(page)
    page.get_by_label("评论", exact=True).fill("字号变化后仍对应同一段原文。")
    wait_annotation_saved(page)
    card = page.locator(".annotation-card")
    annotation_id = card.get_attribute("data-annotation-id")
    assert annotation_id
    annotation_file = scenario.root / "annotations" / f"{annotation_id}.json"
    annotation_bytes = annotation_file.read_bytes()
    assert_highlight_alignment(page, "zh-CN", "示例文字")
    initial_rect = page.locator(".highlight-layer span").first.bounding_box()
    assert initial_rect is not None
    dialog = open_appearance(page)
    dialog.get_by_role("button", name="深色", exact=True).click()
    dialog.get_by_label("阅读字号", exact=True).fill("28")
    dialog.get_by_label("阅读字号", exact=True).press("Tab")
    dialog.get_by_role("button", name="关闭个性化设置", exact=True).click()
    expect(page.locator(".paper-article")).to_have_css("font-size", "28px")
    assert_highlight_alignment(page, "zh-CN", "示例文字")
    enlarged_rect = page.locator(".highlight-layer span").first.bounding_box()
    assert enlarged_rect is not None and enlarged_rect["height"] > initial_rect["height"]
    page.get_by_role("button", name="双语", exact=True).click()
    page.set_viewport_size({"width": 1024, "height": 768})
    assert_highlight_alignment(page, "zh-CN", "示例文字")
    assert_no_horizontal_overflow(page)
    page.screenshot(path="/tmp/knowledge-web-appearance-paper-1024.png", full_page=True)
    page.reload()
    expect(page.locator(".paper-article")).to_have_css("font-size", "28px")
    assert_highlight_alignment(page, "zh-CN", "示例文字")
    expect(card.locator("blockquote")).to_have_text("示例文字")
    assert annotation_file.read_bytes() == annotation_bytes

    select_paper_text(page, "zh-CN", "示例文字")
    add_selected_annotation(page)
    page.get_by_label("评论", exact=True).fill("个性化验收批注。")
    dialog = open_appearance(page)
    dialog.get_by_role("button", name="暖纸", exact=True).click()
    dialog.get_by_label("阅读字号", exact=True).fill("24")
    dialog.get_by_label("阅读字号", exact=True).press("Tab")
    dialog.get_by_role("button", name="关闭个性化设置", exact=True).click()
    expect(page.get_by_label("评论", exact=True)).to_have_value("个性化验收批注。")
    expect(page.locator(".annotation-edit blockquote")).to_have_text("示例文字")
    wait_annotation_saved(page)
    expect(page.locator(".annotation-card")).to_have_count(2)


def test_appearance_keeps_pdf_canvas_and_text_scale(pdf_browser_scenario: BrowserScenario, browser_page: Page) -> None:
    scenario, page = pdf_browser_scenario, browser_page
    page.goto(f"{scenario.url}/?paper={scenario.bundle.paper_id}")
    page.get_by_role("button", name="原 PDF", exact=True).click()
    expect(page.locator(".pdf-text-layer")).to_contain_text("Knowledge appearance PDF")
    zoom = page.locator(".pdf-toolbar").get_by_label("缩放")
    zoom.select_option("1.25")
    expect(page.locator(".pdf-text-layer")).to_have_css("--total-scale-factor", "1.5625")
    expect(page.locator(".pdf-text-layer")).to_contain_text("Knowledge appearance PDF")
    snapshot_script = """element => {
        const canvas = element.querySelector('canvas');
        const layer = element.querySelector('.pdf-text-layer');
        const style = getComputedStyle(layer);
        return {
            canvas: [canvas.width, canvas.height, canvas.style.width, canvas.style.height],
            layer: [style.width, style.height, style.getPropertyValue('--total-scale-factor')],
            text: [...layer.querySelectorAll('span')].map(span => {
                const textStyle = getComputedStyle(span);
                return [span.textContent, textStyle.fontSize, textStyle.transform, textStyle.color];
            }),
        };
    }"""
    before = page.locator(".pdf-viewer").evaluate(snapshot_script)
    canvas_before = hashlib.sha256(page.locator(".pdf-sheet canvas").evaluate("canvas => canvas.toDataURL()").encode()).hexdigest()
    toolbar_before = page.locator(".pdf-toolbar").evaluate("element => getComputedStyle(element).backgroundColor")
    dialog = open_appearance(page)
    dialog.get_by_role("button", name="深色", exact=True).click()
    dialog.get_by_label("阅读字号", exact=True).fill("28")
    dialog.get_by_label("阅读字号", exact=True).press("Tab")
    dialog.get_by_label("源码字号", exact=True).fill("24")
    dialog.get_by_label("源码字号", exact=True).press("Tab")
    dialog.get_by_role("button", name="关闭个性化设置", exact=True).click()
    expect(zoom).to_have_value("1.25")
    expect(page.locator(".pdf-toolbar")).not_to_have_css("background-color", toolbar_before)
    expect(page.locator(".pdf-sheet")).to_have_css("background-color", "rgb(255, 255, 255)")
    assert page.locator(".pdf-viewer").evaluate(snapshot_script) == before
    canvas_after = hashlib.sha256(page.locator(".pdf-sheet canvas").evaluate("canvas => canvas.toDataURL()").encode()).hexdigest()
    assert canvas_after == canvas_before
    page.set_viewport_size({"width": 1024, "height": 768})
    assert_no_horizontal_overflow(page)
    assert page.locator(".pdf-viewer").evaluate(snapshot_script) == before
    page.screenshot(path="/tmp/knowledge-web-appearance-pdf-1024.png", full_page=True)


def test_external_document_changes_update_without_reload(
    browser_scenario: BrowserScenario, browser_page: Page,
) -> None:
    scenario, page = browser_scenario, browser_page
    note = scenario.root / "notes" / "papers" / "reading.md"
    page.goto(f"{scenario.url}/?doc=notes%2Fpapers%2Freading.md")
    expect(page.locator(".markdown-document")).to_contain_text("这是浏览器验收的原始笔记。")
    page.get_by_role("button", name="编辑", exact=True).click()
    note.write_text("---\n标题: 外部修改的标题\n---\n# 外部修改的标题\n\n外部写入的正文。\n", encoding="utf-8")
    expect(page.get_by_label("Markdown 源码", exact=True)).to_contain_text("外部写入的正文。", timeout=3500)
    expect(page.locator(".breadcrumb strong")).to_have_text("外部修改的标题", timeout=3500)
    new_note = scenario.root / "inbox" / "external.md"
    new_note.parent.mkdir(exist_ok=True)
    new_note.write_text("# 外部新建的条目\n", encoding="utf-8")
    added = page.locator(".tree-file[title='inbox/external.md']")
    expect(added).to_have_count(1, timeout=3500)
    renamed = new_note.with_name("renamed.md")
    new_note.rename(renamed)
    expect(added).to_have_count(0, timeout=3500)
    expect(page.locator(".tree-file[title='inbox/renamed.md']")).to_have_count(1, timeout=3500)
    renamed.unlink()
    expect(page.locator(".tree-file[title='inbox/renamed.md']")).to_have_count(0, timeout=3500)
    note.unlink()
    expect(page.get_by_role("alert")).to_contain_text("删除", timeout=3500)
    assert not note.exists()


def test_external_annotation_changes_update_without_reload(
    browser_scenario: BrowserScenario, browser_page: Page,
) -> None:
    scenario, page = browser_scenario, browser_page
    page.goto(f"{scenario.url}/?paper={scenario.bundle.paper_id}&lang=zh-CN")
    select_paper_text(page, "zh-CN", "示例文字")
    expect(page.locator(".annotation-card")).to_have_count(0)
    assert not list((scenario.root / "annotations").glob("*.json"))
    add_selected_annotation(page)
    page.get_by_label("评论", exact=True).fill("自动保存的评论。")
    wait_annotation_saved(page)
    page.get_by_role("button", name="完成", exact=True).click()
    card = page.locator(".annotation-card")
    annotation_id = card.get_attribute("data-annotation-id")
    assert annotation_id
    path = scenario.root / "annotations" / f"{annotation_id}.json"
    annotation = json.loads(path.read_text(encoding="utf-8"))
    annotation["body"] = "外部修改的评论。"
    annotation["color"] = "green"
    path.write_text(json.dumps(annotation, ensure_ascii=False), encoding="utf-8")
    expect(card.locator(".annotation-body")).to_have_text("外部修改的评论。", timeout=3500)
    expect(page.locator(".highlight-layer .highlight-green").first).to_be_visible(timeout=3500)
    path.unlink()
    expect(card).to_have_count(0, timeout=3500)
    expect(page.locator(".highlight-layer span")).to_have_count(0)
    assert not path.exists()
