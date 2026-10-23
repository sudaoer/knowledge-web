from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi import HTTPException

from knowledge_web.documents import DocumentStore


@pytest.fixture
def root(tmp_path: Path) -> Path:
    knowledge = tmp_path / "knowledge"
    (knowledge / "notes" / "papers").mkdir(parents=True)
    (knowledge / "templates").mkdir()
    (knowledge / "library" / "papers" / "sample-paper").mkdir(parents=True)
    (knowledge / "README.md").write_text("# 学习仓库\n", encoding="utf-8")
    (knowledge / "AGENTS.md").write_text("# 维护规则\n", encoding="utf-8")
    return knowledge


def test_bom_crlf_and_frontmatter_survive_browser_roundtrip(root: Path) -> None:
    original = (
        b"\xef\xbb\xbf"
        + '---\r\n标题: "研究记录"\r\n日期: 2026-10-23\r\n主题: [脊柱, 分类]\r\n---\r\n\r\n# 研究记录\r\n正文。\r\n'.encode()
    )
    path = root / "notes" / "record.md"
    path.write_bytes(original)
    os.utime(path, ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
    initial_mtime = path.stat().st_mtime_ns
    store = DocumentStore(root, [])
    document = store.read("notes/record.md")

    assert not document["content"].startswith("\ufeff")
    assert document["metadata"] == {"标题": "研究记录", "日期": "2026-10-23", "主题": ["脊柱", "分类"]}
    unchanged = store.save("notes/record.md", document["content"].replace("\r\n", "\n"), document["revision"])
    assert unchanged["revision"] == document["revision"]
    assert path.read_bytes() == original
    assert path.stat().st_mtime_ns == initial_mtime

    changed = store.save("notes/record.md", document["content"].replace("正文。", "补充正文。"), document["revision"])
    assert path.read_bytes() == original.replace("正文。".encode(), "补充正文。".encode())
    assert changed["revision"] != document["revision"]


def test_unchanged_mixed_line_endings_remain_byte_identical(root: Path) -> None:
    path = root / "notes" / "mixed.md"
    original = "# 标题\r\n第一段\n第二段\r末行".encode()
    path.write_bytes(original)
    store = DocumentStore(root, [])
    document = store.read("notes/mixed.md")
    store.save("notes/mixed.md", document["content"].replace("\r\n", "\n").replace("\r", "\n"), document["revision"])
    assert path.read_bytes() == original


def test_external_editor_and_concurrent_windows_cannot_lose_updates(root: Path) -> None:
    first = DocumentStore(root, [])
    second = DocumentStore(root, [])
    document = first.create("notes/record.md", "初始内容\n")
    barrier = Barrier(2)

    def save(store: DocumentStore, content: str) -> tuple[int, str]:
        barrier.wait(timeout=5)
        try:
            return (200, store.save("notes/record.md", content, document["revision"])["content"])
        except HTTPException as error:
            return (error.status_code, content)

    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = [executor.submit(save, first, "第一窗口\n"), executor.submit(save, second, "第二窗口\n")]
        outcomes = [future.result(timeout=10) for future in pending]
    assert sorted(status for status, _ in outcomes) == [200, 412]
    winner = next(content for status, content in outcomes if status == 200)
    assert (root / "notes" / "record.md").read_text() == winner

    current = first.read("notes/record.md")
    (root / "notes" / "record.md").write_text("外部编辑器新内容\n")
    with pytest.raises(HTTPException) as conflict:
        first.save("notes/record.md", "旧窗口内容\n", current["revision"])
    assert conflict.value.status_code == 412
    assert first.read("notes/record.md")["content"] == "外部编辑器新内容\n"


def test_external_change_while_preparing_atomic_save_is_detected(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = DocumentStore(root, [])
    original = store.create("notes/record.md", "初始内容\n")
    path = root / "notes" / "record.md"
    fsync = os.fsync

    def change_during_sync(descriptor: int) -> None:
        path.write_text("外部保存\n")
        fsync(descriptor)

    monkeypatch.setattr("knowledge_web.documents.os.fsync", change_during_sync)
    with pytest.raises(HTTPException) as conflict:
        store.save("notes/record.md", "网页保存\n", original["revision"])
    assert conflict.value.status_code == 412
    assert path.read_text() == "外部保存\n"
    assert list(path.parent.glob(".knowledge-web-*")) == []


def test_creation_and_write_boundaries(root: Path) -> None:
    store = DocumentStore(root, [])
    new_document = store.create("knowledge/concepts/test-note.md", "# 新概念\n")
    assert new_document["readonly"] is False
    assert new_document["path"] == "knowledge/concepts/test-note.md"
    with pytest.raises(HTTPException) as duplicate:
        store.create(new_document["path"], "不能覆盖\n")
    assert duplicate.value.status_code == 409
    with pytest.raises(HTTPException) as missing_version:
        store.save(new_document["path"], "缺少版本\n", None)
    assert missing_version.value.status_code == 428
    store.save(new_document["path"], "# 更新概念\n", f'"{new_document["revision"]}"')

    readme = store.read("README.md")
    assert readme["readonly"] is False
    store.save("README.md", "# 新入口\n", readme["revision"])
    rules = store.read("AGENTS.md")
    assert rules["readonly"] is True
    with pytest.raises(HTTPException) as rules_error:
        store.save("AGENTS.md", "新规则\n", rules["revision"])
    assert rules_error.value.status_code == 403
    generated_path = root / "library" / "papers" / "sample-paper" / "paper.en.md"
    generated_path.write_text("# Generated paper\n")
    generated = store.read("library/papers/sample-paper/paper.en.md")
    assert generated["readonly"] is True
    with pytest.raises(HTTPException) as generated_error:
        store.save(generated["path"], "更新正文\n", generated["revision"])
    assert generated_error.value.status_code == 403
    assert generated_path.read_text() == "# Generated paper\n"


@pytest.mark.parametrize("path", ["notes/中文.md", "notes/has space.md", "notes/Title.md", "notes/snake_case.md", "notes/test.txt"])
def test_new_names_follow_knowledge_conventions(root: Path, path: str) -> None:
    with pytest.raises(HTTPException) as error:
        DocumentStore(root, []).create(path, "内容\n")
    assert error.value.status_code in {403, 422}
    assert not (root / path).exists()


def test_path_traversal_symlinks_and_explicit_readonly_roots(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "reports"
    outside.mkdir()
    allowed = outside / "approved.md"
    allowed.write_text("# 只读证据\n")
    other = outside / "unapproved.md"
    other.write_text("未授权\n")
    store = DocumentStore(root, [allowed])
    assert store.read("../reports/approved.md")["readonly"] is True
    assert store.resource("notes/papers/note.md", "../../../reports/approved.md") == allowed
    with pytest.raises(HTTPException) as forbidden:
        store.read("../reports/unapproved.md")
    assert forbidden.value.status_code == 403
    with pytest.raises(HTTPException) as readonly:
        store.save("../reports/approved.md", "修改证据", store.read("../reports/approved.md")["revision"])
    assert readonly.value.status_code == 403

    (root / "notes" / "leak.md").symlink_to(other)
    with pytest.raises(HTTPException) as symlink:
        store.read("notes/leak.md")
    assert symlink.value.status_code == 403
    generated = root / "library" / "papers" / "sample-paper" / "paper.en.md"
    generated.write_text("论文原文\n")
    (root / "notes" / "generated.md").symlink_to(generated)
    assert store.read("notes/generated.md")["readonly"] is True
    with pytest.raises(HTTPException) as generated_alias:
        store.save("notes/generated.md", "修改原文", store.read("notes/generated.md")["revision"])
    assert generated_alias.value.status_code == 403
    assert generated.read_text() == "论文原文\n"
    assert store.resolve_link("README.md", "../reports/unapproved.md")["kind"] == "denied"
    assert store.resolve_link("README.md", "javascript:alert(1)")["kind"] == "denied"


def test_directory_resources_filter_hidden_credentials_and_symlink_escapes(root: Path, tmp_path: Path) -> None:
    allowed = tmp_path / "reports"
    allowed.mkdir()
    (allowed / "result.json").write_text("{}")
    (allowed / "figure.png").write_bytes(b"image")
    (allowed / ".env").write_text("凭据")
    (allowed / "secret").mkdir()
    (allowed / "credentials.json").write_text("凭据")
    (allowed / "private.key").write_text("私钥")
    (allowed / "escape").symlink_to(tmp_path)
    store = DocumentStore(root, [allowed])
    resource = store.resource("README.md", "../reports/")
    assert resource == allowed
    assert {entry["name"] for entry in store.directory_entries(resource)} == {"result.json", "figure.png"}
    for sensitive in [".env", "secret", "credentials.json", "private.key", "escape"]:
        with pytest.raises(HTTPException) as forbidden:
            store.resource("README.md", f"../reports/{sensitive}")
        assert forbidden.value.status_code == 403
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("私有仓库地址")
    with pytest.raises(HTTPException) as git:
        store.resource("README.md", ".git/config")
    assert git.value.status_code == 403
    assert store.resolve_link("README.md", "%2egit/config")["kind"] == "denied"


def test_markdown_links_keep_anchors_and_map_papers_annotations_resources(root: Path) -> None:
    store = DocumentStore(root, [])
    store.create("notes/papers/note.md", "# 阅读笔记\n")
    (root / "library" / "papers" / "sample-paper" / "paper.zh-CN.md").write_text("# 论文\n")
    paper = store.resolve_link("notes/papers/note.md", "../../library/papers/sample-paper/paper.zh-CN.md#block-b0028")
    assert paper == {
        "kind": "paper", "path": "library/papers/sample-paper/paper.zh-CN.md",
        "paper_id": "sample-paper", "language": "zh-CN", "anchor": "block-b0028",
    }
    assert store.resolve_link("notes/papers/note.md", "#个人结论") == {
        "kind": "document", "path": "notes/papers/note.md", "anchor": "个人结论",
    }
    annotation_id = "5091cc90-5548-488c-9857-5afab60d5eda"
    (root / "annotations").mkdir()
    (root / "annotations" / f"{annotation_id}.json").write_text(json.dumps({"paper_id": "sample-paper"}))
    annotation = store.resolve_link("notes/papers/note.md", f"../../annotations/{annotation_id}.json")
    assert annotation["kind"] == "annotation"
    assert annotation.get("annotation_id") == annotation_id
    assert annotation.get("paper_id") == "sample-paper"
    assert store.resolve_link("README.md", "notes/papers/")["kind"] == "directory"
    assert store.resolve_link("README.md", "notes/not-created.md")["kind"] == "missing"
    assert store.resolve_link("README.md", "https://example.org/paper#figure") == {
        "kind": "external", "href": "https://example.org/paper#figure",
    }


def test_backlinks_use_markdown_links_and_skip_code_images_external_urls(root: Path) -> None:
    store = DocumentStore(root, [])
    store.create("knowledge/concepts/target.md", "# 目标概念\n[自己](target.md#章节)\n")
    store.create("notes/inline.md", "---\n标题: 行内引用\n---\n[目标](../knowledge/concepts/target.md#章节)\n[再次引用](../knowledge/concepts/target.md)\n")
    store.create("notes/reference.md", "# 参考链接\n[目标][concept]\n\n[concept]: ../knowledge/concepts/target.md\n")
    store.create("notes/unrelated.md", "# 无关\n`[代码](../knowledge/concepts/target.md)`\n\n```markdown\n[代码块](../knowledge/concepts/target.md)\n```\n![图片](../knowledge/concepts/target.md)\n[外部](https://example.org/knowledge/concepts/target.md)\n")
    backlinks = store.backlinks("knowledge/concepts/target.md")
    assert [(item["path"], item["title"]) for item in backlinks] == [
        ("notes/inline.md", "行内引用"), ("notes/reference.md", "参考链接"),
    ]


def test_templates_and_document_list_omit_generated_hidden_and_invalid_utf8(root: Path) -> None:
    (root / "templates" / "concept-note.md").write_text("---\n标题: 概念模板\n---\n# 标题\n")
    (root / "templates" / "README.md").write_text("# 模板目录\n")
    (root / "library" / "papers" / "sample-paper" / "paper.en.md").write_text("# Paper\n")
    (root / "notes" / ".private.md").write_text("私密\n")
    (root / "notes" / "legacy.md").write_bytes(b"\xff\xfe")
    store = DocumentStore(root, [])
    assert store.templates() == [{"path": "templates/concept-note.md", "title": "概念模板", "readonly": False}]
    paths = {document["path"] for document in store.list_documents()}
    assert paths == {"README.md", "AGENTS.md", "templates/concept-note.md", "templates/README.md"}
    with pytest.raises(HTTPException) as invalid_utf8:
        store.read("notes/legacy.md")
    assert invalid_utf8.value.status_code == 422


def test_invalid_yaml_remains_editable_without_reformatting(root: Path) -> None:
    store = DocumentStore(root, [])
    content = "---\n标题: [未完成\n---\n# 草稿\n"
    document = store.create("inbox/draft.md", content)
    assert document["metadata"] == {}
    saved = store.save("inbox/draft.md", content + "继续整理\n", document["revision"])
    assert saved["content"] == content + "继续整理\n"
