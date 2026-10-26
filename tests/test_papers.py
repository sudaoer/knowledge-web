from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path
from typing import Literal

import httpx
import pytest
from fastapi import HTTPException
from markdown_it import MarkdownIt

from knowledge_web import papers
from knowledge_web.paper_models import (
    BundleArtifact,
    BundleMedia,
    BundleTranslation,
    Document,
    DocumentBlock,
    PaperBundle,
    PaperMetadata,
    Segment,
    SourceReference,
)
from knowledge_web.papers import PaperStore, file_url_to_path
from knowledge_web.vendor_paper import (
    canonical_json_bytes,
    render_algorithm_markdown,
    render_bundle_markdown,
)

PDF_BYTES = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


MEDIA_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 24, 16, 8, 2, 0, 0, 0))
    + _png_chunk(b"IDAT", zlib.compress((b"\x00" + b"\x37\x64\x51" * 24) * 16))
    + _png_chunk(b"IEND", b"")
)


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def write_bundle_fixture(root: Path) -> tuple[Path, PaperBundle]:
    title = "Example paper"
    body = "Example text with a URL https://example.org/ and formula $x$."
    document = Document(
        job_id="example-23456789-abcd",
        metadata=PaperMetadata(title=title, creators=["研究者"], date="2026", tags=["测试"]),
        source=SourceReference(
            library_prefix="users/0", item_key="23456789", item_version=1,
            attachment_key="ABCDEFGH", attachment_version=2,
            original_path="/untrusted/source.pdf", sha256=_sha(PDF_BYTES),
        ),
        blocks=[
            DocumentBlock(id="b0001", kind="paragraph", page=0, source=body, segment_id="b0001.text"),
            DocumentBlock(id="b0002", kind="figure", page=0, asset="images/figure.png"),
        ],
        segments=[
            Segment(id="meta.title", role="title", source=title, source_hash=_sha(title.encode())),
            Segment(id="b0001.text", role="paragraph", source=body, source_hash=_sha(body.encode()), protected=["https://example.org/", "$x$"]),
        ],
    )
    translations = [
        BundleTranslation(id="meta.title", source_hash=document.segments[0].source_hash, target="示例论文"),
        BundleTranslation(id="b0001.text", source_hash=document.segments[1].source_hash, target="包含 URL https://example.org/ 和公式 $x$ 的示例文字。"),
    ]
    digest = _sha(MEDIA_BYTES)
    media = [BundleMedia(asset="images/figure.png", path=f"media/{digest}.png", sha256=digest, size=len(MEDIA_BYTES), media_type="image/png")]
    bundle = PaperBundle(
        bundle_revision="", paper_id="example-paper-23456789", job_id=document.job_id,
        document_sha256="", translations_sha256="", document=document,
        translations=translations, artifacts=[], media=media,
    )
    directory = root / "library" / "papers" / bundle.paper_id
    (directory / "media").mkdir(parents=True)
    (directory / media[0].path).write_bytes(MEDIA_BYTES)
    publish_bundle(directory, bundle)
    return directory, bundle


def publish_bundle(directory: Path, bundle: PaperBundle) -> None:
    doc = bundle.document.model_dump(mode="json")
    translations = [entry.model_dump(mode="json") for entry in bundle.translations]
    bundle.document_sha256 = _sha(canonical_json_bytes(doc))
    bundle.translations_sha256 = _sha(canonical_json_bytes(translations))
    bundle.bundle_revision = "sha256:" + _sha(canonical_json_bytes({
        "schema_version": 1, "document": doc, "translations": translations,
        "media": [entry.model_dump(mode="json") for entry in bundle.media],
    }))
    artifacts: list[BundleArtifact] = []
    names: list[tuple[Literal["paper.en.md", "paper.zh-CN.md"], Literal["en", "zh-CN"]]] = [
        ("paper.en.md", "en"), ("paper.zh-CN.md", "zh-CN"),
    ]
    for name, language in names:
        content = render_bundle_markdown(
            bundle.document, {entry.id: entry.target for entry in bundle.translations},
            language=language, paper_id=bundle.paper_id, revision=bundle.bundle_revision,
            document_sha256=bundle.document_sha256,
            media_mapping={entry.asset: entry.path for entry in bundle.media},
        ).encode()
        (directory / name).write_bytes(content)
        artifacts.append(BundleArtifact(path=name, sha256=_sha(content), size=len(content)))
    bundle.artifacts = artifacts
    (directory / "paper.json").write_bytes(canonical_json_bytes(bundle.model_dump(mode="json")))


def test_complete_bundle_and_registered_assets(tmp_path: Path) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    store = PaperStore(tmp_path)
    result = store.list_papers()
    assert result["errors"] == []
    assert result["papers"][0]["title_zh"] == "示例论文"
    assert store.get(bundle.paper_id) == json.loads((directory / "paper.json").read_bytes())
    assert store.asset(bundle.paper_id, bundle.media[0].path).read_bytes() == MEDIA_BYTES
    assert store.asset(bundle.paper_id, "paper.zh-CN.md").is_file()
    for name in ("paper.json", "../../secret.txt", "source.pdf"):
        with pytest.raises(HTTPException) as exc:
            store.asset(bundle.paper_id, name)
        assert exc.value.status_code == 404


def test_algorithm_bundle_renders_translated_steps_and_preserves_math(tmp_path: Path) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    source = "Algorithm 1\nfor $t=1$ do\n    Update $x_t$\nend for"
    target = "算法 1\n对于 $t=1$ 执行\n    更新 $x_t$\n结束循环"
    segment = Segment(
        id="b0037.text", role="algorithm", source=source,
        source_hash=_sha(source.encode()), protected=["$t=1$", "$x_t$"],
    )
    bundle.document.blocks.append(DocumentBlock(
        id="b0037", kind="algorithm", page=2, source=source, segment_id=segment.id,
    ))
    bundle.document.segments.append(segment)
    bundle.translations.append(BundleTranslation(
        id=segment.id, source_hash=segment.source_hash, target=target,
    ))
    publish_bundle(directory, bundle)
    store = PaperStore(tmp_path)
    assert store.get(bundle.paper_id)["bundle_revision"] == bundle.bundle_revision
    english = (directory / "paper.en.md").read_text()
    chinese = (directory / "paper.zh-CN.md").read_text()
    assert '> &nbsp;&nbsp;&nbsp;&nbsp;Update $x_t$\\\n' in english
    assert '> &nbsp;&nbsp;&nbsp;&nbsp;更新 $x_t$\\\n' in chinese
    assert '<a id="block-b0037"></a>' in chinese
    assert 'role="algorithm"' in chinese
    assert "````text" not in chinese
    bundle.translations[-1].target = target.replace("$x_t$", "x_t")
    publish_bundle(directory, bundle)
    with pytest.raises(HTTPException) as exc:
        store.get(bundle.paper_id)
    assert exc.value.status_code == 503


def test_algorithm_markdown_preserves_numbering_tabs_and_literal_html() -> None:
    source = "# Algorithm\n7. Update $x < y$\n> Return\n \t- Keep $x\t+ y$\n<img src=x>\n"
    rendered = render_algorithm_markdown(source)
    assert "> \\# Algorithm" in rendered
    assert "> 7\\. Update $x < y$" in rendered
    assert "> &gt; Return" in rendered
    assert "> &nbsp;&nbsp;&nbsp;&nbsp;\\- Keep $x\t+ y$" in rendered
    assert "&lt;img src=x&gt;" in rendered
    tokens = MarkdownIt("commonmark", {"html": True}).parse(rendered)
    assert sum(token.type == "blockquote_open" for token in tokens) == 1
    assert not any(token.type in {"heading_open", "ordered_list_open", "bullet_list_open", "html_block"} for token in tokens)
    children = [child for token in tokens for child in (token.children or [])]
    assert sum(token.type == "hardbreak" for token in children) == 4
    assert not any(line.endswith((" ", "\t")) for line in rendered.splitlines())


def test_algorithm_markdown_keeps_inline_formats_and_escapes_block_delimiters() -> None:
    source = "**Algorithm 1**\n*Step*\n`value`\n===\n--\n---\n***\n~~~\n"
    rendered = render_algorithm_markdown(source)
    assert "> **Algorithm 1**" in rendered
    assert "> *Step*" in rendered
    assert "> `value`" in rendered
    tokens = MarkdownIt("commonmark", {"html": True}).parse(rendered)
    assert sum(token.type == "blockquote_open" for token in tokens) == 1
    assert not any(token.type in {"heading_open", "hr", "fence", "code_block"} for token in tokens)
    children = [child for token in tokens for child in (token.children or [])]
    assert sum(token.type == "strong_open" for token in children) == 1
    assert sum(token.type == "em_open" for token in children) == 1
    assert sum(token.type == "code_inline" for token in children) == 1


def test_returned_payload_cannot_modify_cached_snapshot(tmp_path: Path) -> None:
    _, bundle = write_bundle_fixture(tmp_path)
    store = PaperStore(tmp_path)
    payload = store.get(bundle.paper_id)
    payload["paper_id"] = "changed"
    assert store.get(bundle.paper_id)["paper_id"] == bundle.paper_id


@pytest.mark.parametrize("field", ["bundle_revision", "document_sha256", "translations_sha256"])
def test_rejects_manifest_hash_changes(tmp_path: Path, field: str) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    payload = bundle.model_dump(mode="json")
    payload[field] = "0" * 64
    (directory / "paper.json").write_bytes(canonical_json_bytes(payload))
    result = PaperStore(tmp_path).list_papers()
    assert not result["papers"]
    assert result["errors"][0]["paper_id"] == bundle.paper_id


@pytest.mark.parametrize("filename", ["paper.en.md", "paper.zh-CN.md", "media"])
def test_detects_corruption_after_snapshot_cached(tmp_path: Path, filename: str) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    store = PaperStore(tmp_path)
    store.get(bundle.paper_id)
    path = directory / (bundle.media[0].path if filename == "media" else filename)
    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(HTTPException) as exc:
        store.get(bundle.paper_id)
    assert exc.value.status_code == 503


def test_rejects_unregistered_media_and_symlink(tmp_path: Path) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    extra = directory / "media" / "extra.png"
    extra.write_bytes(b"extra")
    store = PaperStore(tmp_path)
    with pytest.raises(HTTPException):
        store.get(bundle.paper_id)
    extra.unlink()
    media = directory / bundle.media[0].path
    media.unlink()
    outside = tmp_path / "outside.png"
    outside.write_bytes(MEDIA_BYTES)
    media.symlink_to(outside)
    with pytest.raises(HTTPException):
        store.get(bundle.paper_id)


def test_rejects_symlinked_paper_directory(tmp_path: Path) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    moved = tmp_path / "moved"
    directory.rename(moved)
    directory.symlink_to(moved, target_is_directory=True)
    with pytest.raises(HTTPException) as exc:
        PaperStore(tmp_path).get(bundle.paper_id)
    assert exc.value.status_code == 403


@pytest.mark.parametrize("change", ["segment", "protected", "schema", "artifact", "reference"])
def test_rejects_semantically_inconsistent_bundle(tmp_path: Path, change: str) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    if change == "segment":
        bundle.document.segments[1].source_hash = "0" * 64
        bundle.translations[1].source_hash = "0" * 64
    elif change == "protected":
        bundle.translations[1].target = "删除了受保护链接"
    elif change == "reference":
        bundle.document.segments[1].source = "Changed source"
        digest = _sha(b"Changed source")
        bundle.document.segments[1].source_hash = digest
        bundle.document.segments[1].protected = []
        bundle.translations[1].source_hash = digest
    publish_bundle(directory, bundle)
    if change == "schema":
        payload = bundle.model_dump(mode="json")
        payload["schema_version"] = 2
        (directory / "paper.json").write_bytes(canonical_json_bytes(payload))
    elif change == "artifact":
        path = directory / "paper.en.md"
        content = path.read_bytes().replace(b"Example paper", b"False title")
        path.write_bytes(content)
        bundle.artifacts[0].sha256 = _sha(content)
        bundle.artifacts[0].size = len(content)
        (directory / "paper.json").write_bytes(canonical_json_bytes(bundle.model_dump(mode="json")))
    with pytest.raises(HTTPException) as exc:
        PaperStore(tmp_path).get(bundle.paper_id)
    assert exc.value.status_code == 503


def test_update_retries_and_publishes_only_complete_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    store = PaperStore(tmp_path)
    initial = store.get(bundle.paper_id)["bundle_revision"]
    bundle.translations[0].target = "更新后的标题"
    publish_bundle(directory, bundle)
    markdown = directory / "paper.zh-CN.md"
    complete = markdown.read_bytes()
    markdown.unlink()
    sleeps: list[float] = []

    def finish_update(delay: float) -> None:
        sleeps.append(delay)
        markdown.write_bytes(complete)

    monkeypatch.setattr(papers.time, "sleep", finish_update)
    assert store.get(bundle.paper_id)["bundle_revision"] != initial
    assert len(sleeps) == 1


def test_pdf_prefers_verified_work_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, bundle = write_bundle_fixture(tmp_path)
    pdf2html = tmp_path / "pdf2html"
    pdf = pdf2html / ".work" / "jobs" / bundle.job_id / "source.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(PDF_BYTES)

    def no_network(*_args: object, **_kwargs: object) -> None:
        pytest.fail("已有工作副本时不应访问 Zotero")

    monkeypatch.setattr(httpx, "Client", no_network)
    store = PaperStore(tmp_path, pdf2html)
    assert store.pdf(bundle.paper_id) == pdf
    assert store.pdf_status(bundle.paper_id) == {"available": True, "sha256": _sha(PDF_BYTES)}
    pdf.write_bytes(PDF_BYTES + b"changed")
    with pytest.raises(HTTPException) as exc:
        store.pdf(bundle.paper_id)
    assert exc.value.status_code == 503
    assert "哈希" in str(exc.value.detail)


def test_pdf_uses_exact_readonly_zotero_attachment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, bundle = write_bundle_fixture(tmp_path)
    pdf = tmp_path / "zotero.pdf"
    pdf.write_bytes(PDF_BYTES)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=pdf.as_uri())

    client = httpx.Client(transport=httpx.MockTransport(handler))

    def client_factory(**_kwargs: object) -> httpx.Client:
        return client

    monkeypatch.setattr(httpx, "Client", client_factory)
    assert PaperStore(tmp_path).pdf(bundle.paper_id) == pdf
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert str(requests[0].url) == "http://localhost:23119/api/users/0/items/ABCDEFGH/file/view/url"


@pytest.mark.parametrize("status,expected", [(404, "尚未下载"), (403, "启用本地 API"), (500, "暂不可用")])
def test_unavailable_pdf_has_explicit_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int, expected: str) -> None:
    _, bundle = write_bundle_fixture(tmp_path)
    client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(status)))

    def client_factory(**_kwargs: object) -> httpx.Client:
        return client

    monkeypatch.setattr(httpx, "Client", client_factory)
    store = PaperStore(tmp_path)
    result = store.pdf_status(bundle.paper_id)
    assert result["available"] is False
    assert expected in result.get("reason", "")
    assert store.get(bundle.paper_id)["paper_id"] == bundle.paper_id


def test_wsl_attachment_mapping_does_not_touch_windows_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(papers, "_is_wsl", lambda: True)
    assert file_url_to_path("file:///C:/Users/Name/My%20Paper.pdf") == Path("/mnt/c/Users/Name/My Paper.pdf")
    assert file_url_to_path("file:///tmp/example.pdf") == Path("/tmp/example.pdf")
    for url in ("https://example.org/pdf", "file://remote/share.pdf", "file:relative.pdf", "file:///tmp/a.pdf?bad=1"):
        with pytest.raises(HTTPException):
            file_url_to_path(url)


def test_no_access_via_original_path_or_attachment_path_injection(tmp_path: Path) -> None:
    directory, bundle = write_bundle_fixture(tmp_path)
    bundle.document.source.attachment_key = "../../secret"
    publish_bundle(directory, bundle)
    with pytest.raises(HTTPException) as exc:
        PaperStore(tmp_path).pdf(bundle.paper_id)
    assert exc.value.status_code == 503
