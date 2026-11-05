from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from knowledge_web.config import AppConfig, set_password
from knowledge_web.models import Annotation, AnnotationTarget, SourceIdentity
from knowledge_web.paper_models import BundleTranslation, DocumentNote, PaperBundle, Segment
from knowledge_web.server import create_app
from test_papers import PDF_BYTES, publish_bundle, write_bundle_fixture


@dataclass
class ApiScenario:
    root: Path
    config: AppConfig
    directory: Path
    bundle: PaperBundle
    client: TestClient


@pytest.fixture
def api(tmp_path: Path) -> Iterator[ApiScenario]:
    root = tmp_path / "knowledge"
    (root / "notes").mkdir(parents=True)
    (root / "templates").mkdir()
    (root / "README.md").write_text("# 学习仓库\n", encoding="utf-8")
    (root / "templates" / "concept-note.md").write_text("# 概念模板\n", encoding="utf-8")
    directory, bundle = write_bundle_fixture(root)
    pdf2html = tmp_path / "pdf2html"
    source = pdf2html / ".work" / "jobs" / bundle.job_id / "source.pdf"
    source.parent.mkdir(parents=True)
    source.write_bytes(PDF_BYTES)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "result.json").write_text('{"结果":1}', encoding="utf-8")
    (reports / ".env").write_text("测试私密内容", encoding="utf-8")
    config = AppConfig(root, tmp_path / "state", pdf2html, [reports])
    with TestClient(create_app(config), base_url="http://127.0.0.1:52643", client=("127.0.0.1", 48321)) as client:
        yield ApiScenario(root, config, directory, bundle, client)


def annotation_for(bundle: PaperBundle, *, body: str = "需要复核这一段证据") -> Annotation:
    source = bundle.document.source
    text = bundle.document.blocks[0].source
    return Annotation(
        id=str(uuid4()), paper_id=bundle.paper_id, bundle_revision=bundle.bundle_revision,
        source=SourceIdentity(
            library_prefix=source.library_prefix, item_key=source.item_key,
            attachment_key=source.attachment_key, sha256=source.sha256,
        ),
        targets=[AnnotationTarget(
            kind="text", block_id="b0001", field="source", language="en",
            content_hash=hashlib.sha256(text.encode()).hexdigest(), exact="Example",
            start=0, end=7,
        )],
        body=body, created_at=datetime(2026, 10, 23, tzinfo=UTC),
        updated_at=datetime(2026, 10, 23, tzinfo=UTC),
    )


def test_document_workflow_detects_window_and_external_conflicts(api: ApiScenario) -> None:
    client = api.client
    workspace = client.get("/api/workspace")
    assert workspace.status_code == 200
    assert workspace.json()["workspace_id"] == api.config.workspace_id
    assert workspace.json()["templates"][0]["path"] == "templates/concept-note.md"
    assert workspace.headers["cache-control"] == "no-store"

    path = "notes/research.md"
    content = "---\n标题: 脊柱研究\n---\n# Classification 基线\n脊柱分类。\n"
    created = client.post("/api/documents", json={"path": path, "content": content})
    assert created.status_code == 201
    assert created.headers["etag"] == f'"{hashlib.sha256(content.encode()).hexdigest()}"'
    assert client.post("/api/documents", json={"path": path, "content": "覆盖"}).status_code == 409
    read = client.get("/api/documents", params={"path": path})
    assert read.json()["content"] == content
    assert read.json()["metadata"]["标题"] == "脊柱研究"
    assert read.headers["etag"] == created.headers["etag"]

    assert client.put("/api/documents", params={"path": path}, json={"content": "无版本"}).status_code == 428
    saved = client.put("/api/documents", params={"path": path}, headers={"If-Match": read.headers["etag"]}, json={"content": content + "新内容\n"})
    assert saved.status_code == 200
    assert saved.headers["etag"] != read.headers["etag"]
    stale = client.put("/api/documents", params={"path": path}, headers={"If-Match": read.headers["etag"]}, json={"content": "另一窗口"})
    assert stale.status_code == 412
    (api.root / path).write_text("外部编辑器最新内容\n", encoding="utf-8")
    external = client.put("/api/documents", params={"path": path}, headers={"If-Match": saved.headers["etag"]}, json={"content": "旧草稿"})
    assert external.status_code == 412
    assert client.get("/api/documents", params={"path": path}).json()["content"] == "外部编辑器最新内容\n"


def test_resources_resolve_and_generated_content_stay_readonly(api: ApiScenario) -> None:
    client = api.client
    generated_path = f"library/papers/{api.bundle.paper_id}/paper.zh-CN.md"
    generated = client.get("/api/documents", params={"path": generated_path})
    assert generated.status_code == 200 and generated.json()["readonly"] is True
    assert client.put("/api/documents", params={"path": generated_path}, headers={"If-Match": generated.headers["etag"]}, json={"content": "修改论文"}).status_code == 403
    assert client.post("/api/documents", json={"path": "../reports/escape.md", "content": "越界写入"}).status_code == 403
    assert client.get("/api/resources", params={"from": "README.md", "path": "../reports/result.json"}).json() == {"结果": 1}
    entries = client.get("/api/resources", params={"from": "README.md", "path": "../reports/"})
    assert entries.status_code == 200
    assert entries.json() == {"kind": "directory", "entries": [{"name": "result.json", "path": "../reports/result.json", "is_dir": False}]}
    assert client.get("/api/resources", params={"from": "README.md", "path": "../reports/.env"}).status_code == 403
    assert client.get("/api/resources", params={"from": "README.md", "path": "../../unapproved"}).status_code == 403
    link = client.get("/api/resolve", params={"from": "notes/research.md", "href": f"../{generated_path}#block-b0001"})
    assert link.status_code == 200
    assert link.json() == {"kind": "paper", "path": generated_path, "paper_id": api.bundle.paper_id, "language": "zh-CN", "anchor": "block-b0001"}
    assert client.get("/api/resolve", params={"from": "README.md", "href": "javascript:alert(1)"}).json()["kind"] == "denied"
    assert client.get("/api/resolve", params={"from": "README.md", "href": "notes/"}).json()["kind"] == "directory"


def test_annotation_crud_uses_etags_and_independent_files(api: ApiScenario) -> None:
    client = api.client
    annotation = annotation_for(api.bundle)
    payload = annotation.model_dump(mode="json")
    created = client.post("/api/annotations", json=payload)
    assert created.status_code == 201, created.text
    assert client.post("/api/annotations", json=payload).status_code == 409
    assert (api.root / "annotations" / f"{annotation.id}.json").is_file()
    endpoint = f"/api/annotations/{annotation.id}"
    read = client.get(endpoint)
    assert read.status_code == 200
    assert read.headers["etag"] == created.headers["etag"]
    assert client.get("/api/annotations", params={"paper_id": api.bundle.paper_id}).json()[0]["annotation"]["id"] == annotation.id
    payload["body"] = "补充批注"
    assert client.put(endpoint, json=payload).status_code == 428
    saved = client.put(endpoint, json=payload, headers={"If-Match": read.headers["etag"]})
    assert saved.status_code == 200 and saved.json()["annotation"]["body"] == "补充批注"
    assert client.put(endpoint, json=payload, headers={"If-Match": read.headers["etag"]}).status_code == 412
    assert client.delete(endpoint).status_code == 428
    assert client.delete(endpoint, headers={"If-Match": read.headers["etag"]}).status_code == 412
    assert client.delete(endpoint, headers={"If-Match": saved.headers["etag"]}).status_code == 204
    assert client.get(endpoint).status_code == 404
    assert not (api.root / "annotations" / f"{annotation.id}.json").exists()


def test_annotation_rejects_wrong_source_revision_and_unknown_block(api: ApiScenario) -> None:
    annotation = annotation_for(api.bundle)
    wrong_source = annotation.model_copy(update={"source": annotation.source.model_copy(update={"sha256": "0" * 64})})
    assert api.client.post("/api/annotations", json=wrong_source.model_dump(mode="json")).status_code == 409
    stale = annotation.model_copy(update={"bundle_revision": "sha256:" + "0" * 64})
    assert api.client.post("/api/annotations", json=stale.model_dump(mode="json")).status_code == 409
    invalid_block = annotation.model_copy(update={"targets": [annotation.targets[0].model_copy(update={"block_id": "b9999"})]})
    assert api.client.post("/api/annotations", json=invalid_block.model_dump(mode="json")).status_code == 422
    invalid_range = annotation.model_dump(mode="json")
    invalid_range["targets"][0]["end"] = -1
    response = api.client.post("/api/annotations", json=invalid_range)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_annotation_external_edit_during_atomic_save_returns_conflict(api: ApiScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    annotation = annotation_for(api.bundle)
    payload = annotation.model_dump(mode="json")
    created = api.client.post("/api/annotations", json=payload)
    assert created.status_code == 201
    path = api.root / "annotations" / f"{annotation.id}.json"
    fsync = os.fsync
    external = annotation.model_copy(update={"body": "外部编辑器保存的批注"}).model_dump_json().encode()

    def change_during_sync(descriptor: int) -> None:
        path.write_bytes(external)
        fsync(descriptor)

    monkeypatch.setattr("knowledge_web.annotations.os.fsync", change_during_sync)
    payload["body"] = "网页的较旧编辑"
    response = api.client.put(f"/api/annotations/{annotation.id}", json=payload, headers={"If-Match": created.headers["etag"]})
    assert response.status_code == 412
    assert path.read_bytes() == external
    assert list(path.parent.glob(".*.tmp")) == []


def test_annotation_creation_does_not_overwrite_same_uuid_created_during_save(api: ApiScenario, monkeypatch: pytest.MonkeyPatch) -> None:
    annotation = annotation_for(api.bundle)
    path = api.root / "annotations" / f"{annotation.id}.json"
    fsync = os.fsync
    competing = annotation.model_copy(update={"body": "另一个写入者先创建"}).model_dump_json().encode()

    def create_during_sync(descriptor: int) -> None:
        path.write_bytes(competing)
        fsync(descriptor)

    monkeypatch.setattr("knowledge_web.annotations.os.fsync", create_during_sync)
    response = api.client.post("/api/annotations", json=annotation.model_dump(mode="json"))
    assert response.status_code == 409
    assert path.read_bytes() == competing
    assert list(path.parent.glob(".*.tmp")) == []


def test_old_annotation_remains_editable_but_anchor_changes_need_current_bundle(api: ApiScenario) -> None:
    annotation = annotation_for(api.bundle)
    payload = annotation.model_dump(mode="json")
    created = api.client.post("/api/annotations", json=payload)
    assert created.status_code == 201
    api.bundle.translations[0].target = "更新标题后的论文"
    publish_bundle(api.directory, api.bundle)
    assert api.client.get(f"/api/papers/{api.bundle.paper_id}").json()["bundle_revision"] != annotation.bundle_revision

    payload["body"] = "旧锚点保留，补充说明"
    payload["color"] = "green"
    endpoint = f"/api/annotations/{annotation.id}"
    saved = api.client.put(endpoint, json=payload, headers={"If-Match": created.headers["etag"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["annotation"]["bundle_revision"] == annotation.bundle_revision
    payload["targets"][0]["exact"] = "Example text"
    payload["targets"][0]["end"] = 12
    stale_anchor = api.client.put(endpoint, json=payload, headers={"If-Match": saved.headers["etag"]})
    assert stale_anchor.status_code == 409
    payload["bundle_revision"] = api.bundle.bundle_revision
    current_anchor = api.client.put(endpoint, json=payload, headers={"If-Match": saved.headers["etag"]})
    assert current_anchor.status_code == 200
    assert current_anchor.json()["annotation"]["targets"][0]["exact"] == "Example text"


def test_search_finds_chinese_english_papers_and_annotations_and_refreshes(api: ApiScenario) -> None:
    path = "notes/classification.md"
    assert api.client.post("/api/documents", json={"path": path, "content": "# Classification 分类\n脊柱分类验证。\n"}).status_code == 201
    for query in ("脊", "脊柱", "CLASSIFICATION"):
        results = api.client.get("/api/search", params={"q": query})
        assert results.status_code == 200
        assert any(item.get("path") == path and item["kind"] == "document" for item in results.json())
    for query in ("Example text", "示例文字"):
        results = api.client.get("/api/search", params={"q": query}).json()
        assert any(item.get("block_id") == "b0001" and item["kind"] == "paper" for item in results)
    annotation = annotation_for(api.bundle, body="需要重新定位的批注证据")
    created = api.client.post("/api/annotations", json=annotation.model_dump(mode="json"))
    assert created.status_code == 201
    assert any(item.get("annotation_id") == annotation.id for item in api.client.get("/api/search", params={"q": "定位"}).json())
    (api.root / path).write_text("# 外部编辑\n增量更新。\n", encoding="utf-8")
    assert any(item.get("path") == path for item in api.client.get("/api/search", params={"q": "增量更新"}).json())
    assert all(item.get("path") != path for item in api.client.get("/api/search", params={"q": "classification"}).json())
    assert api.client.delete(f"/api/annotations/{annotation.id}", headers={"If-Match": created.headers["etag"]}).status_code == 204
    assert api.client.get("/api/search", params={"q": "定位"}).json() == []


def test_search_indexes_front_matter_and_endnote_sources_and_translations(api: ApiScenario) -> None:
    front = DocumentNote(
        id="n-front", kind="author_note", page=0, source="Competing interest disclosure.",
        segment_id="n-front.text",
    )
    endnote = DocumentNote(
        id="n-end", kind="endnote", marker="1", page=1, source="Additional verification details.",
        segment_id="n-end.text",
    )
    api.bundle.document.front_matter_notes.append(front)
    api.bundle.document.endnotes.append(endnote)
    for note, target in ((front, "前言利益披露说明。"), (endnote, "附注补充核验步骤。")):
        digest = hashlib.sha256(note.source.encode()).hexdigest()
        api.bundle.document.segments.append(Segment(
            id=note.segment_id, role="note", source=note.source, source_hash=digest,
        ))
        api.bundle.translations.append(BundleTranslation(id=note.segment_id, source_hash=digest, target=target))
    publish_bundle(api.directory, api.bundle)

    assert api.client.get(f"/api/papers/{api.bundle.paper_id}").status_code == 200
    for query, expected_id in (
        ("Competing interest", front.id), ("利益披露", front.id),
        ("Additional verification", endnote.id), ("补充核验", endnote.id),
    ):
        response = api.client.get("/api/search", params={"q": query})
        assert response.status_code == 200
        matches = response.json()
        assert len(matches) == 1
        assert matches[0]["kind"] == "paper"
        assert matches[0]["paper_id"] == api.bundle.paper_id
        assert matches[0]["block_id"] == expected_id


def test_annotation_navigation_follows_current_paper_after_bundle_rename(api: ApiScenario) -> None:
    annotation = annotation_for(api.bundle, body="重命名回链检查")
    created = api.client.post("/api/annotations", json=annotation.model_dump(mode="json"))
    assert created.status_code == 201
    original_bytes = (api.root / "annotations" / f"{annotation.id}.json").read_bytes()
    initial_results = api.client.get("/api/search", params={"q": "回链检查"}).json()
    assert initial_results[0]["paper_id"] == annotation.paper_id

    renamed_id = "renamed-paper-23456789"
    renamed_directory = api.directory.with_name(renamed_id)
    api.directory.rename(renamed_directory)
    api.bundle.paper_id = renamed_id
    publish_bundle(renamed_directory, api.bundle)
    assert api.client.get(f"/api/papers/{renamed_id}").status_code == 200

    current_results = api.client.get("/api/search", params={"q": "回链检查"}).json()
    assert current_results[0]["annotation_id"] == annotation.id
    assert current_results[0]["paper_id"] == renamed_id
    read = api.client.get(f"/api/annotations/{annotation.id}")
    assert read.status_code == 200
    assert read.json()["current_paper_id"] == renamed_id
    assert read.json()["annotation"]["paper_id"] == annotation.paper_id
    assert read.headers["etag"] == created.headers["etag"]
    listed = api.client.get("/api/annotations", params={"paper_id": renamed_id}).json()
    assert listed[0]["annotation"]["id"] == annotation.id
    assert (api.root / "annotations" / f"{annotation.id}.json").read_bytes() == original_bytes


def test_pdf_api_supports_verified_byte_ranges(api: ApiScenario) -> None:
    endpoint = f"/api/papers/{api.bundle.paper_id}/pdf"
    assert api.client.get(endpoint + "-status").json()["available"] is True
    complete = api.client.get(endpoint)
    assert complete.status_code == 200 and complete.content == PDF_BYTES
    assert complete.headers["content-type"] == "application/pdf"
    partial = api.client.get(endpoint, headers={"Range": "bytes=0-7"})
    assert partial.status_code == 206
    assert partial.content == PDF_BYTES[:8]
    assert partial.headers["content-range"] == f"bytes 0-7/{len(PDF_BYTES)}"
    assert api.client.get(endpoint, headers={"Range": "bytes=-6"}).content == PDF_BYTES[-6:]
    assert api.client.get(endpoint, headers={"Range": "bytes=999999-"}).status_code == 416
    source = api.config.pdf2html_root
    assert source is not None
    (source / ".work" / "jobs" / api.bundle.job_id / "source.pdf").write_bytes(PDF_BYTES + b"changed")
    invalid = api.client.get(endpoint)
    assert invalid.status_code == 503
    assert "哈希" in invalid.json()["detail"]


@pytest.mark.parametrize("host", ["192.168.1.7", "10.147.20.39", "100.64.0.0", "100.91.210.83", "100.127.255.255"])
def test_lan_session_requires_password_and_sets_private_cookie(api: ApiScenario, host: str) -> None:
    config = replace(api.config, lan=True, host="0.0.0.0")
    password = "integration-test-password"
    set_password(config, password)
    with TestClient(create_app(config), base_url=f"http://{host}:52643", client=("192.168.1.8", 48322)) as client:
        assert client.get("/api/workspace").status_code == 401
        assert client.get(f"/papers/{api.bundle.paper_id}/paper.en.md").status_code == 401
        assert client.post("/api/session", json={"password": "wrong-password"}).status_code == 401
        login = client.post("/api/session", json={"password": password})
        assert login.status_code == 200
        cookie = login.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get("/api/workspace").status_code == 200
        assert client.get(f"/papers/{api.bundle.paper_id}/paper.en.md").status_code == 200
    with TestClient(create_app(config), base_url=f"http://{host}:52643", client=("192.168.1.9", 48323)) as other:
        assert other.get("/api/workspace").status_code == 401


@pytest.mark.parametrize("host", ["100.63.255.255", "100.128.0.0", "8.8.8.8", "untrusted.example"])
def test_lan_rejects_public_and_untrusted_hosts(api: ApiScenario, host: str) -> None:
    config = replace(api.config, lan=True, host="0.0.0.0")
    with TestClient(create_app(config), base_url=f"http://{host}:52643", client=("192.168.1.8", 48322)) as client:
        assert client.get("/api/workspace").status_code == 403


def test_local_mode_rejects_shared_address_hosts(api: ApiScenario) -> None:
    assert api.client.get("/api/workspace", headers={"Host": "100.91.210.83:52643"}).status_code == 403


def test_host_origin_and_cross_site_requests_are_rejected(api: ApiScenario) -> None:
    client = api.client
    assert client.get("/api/workspace", headers={"Host": "untrusted.example"}).status_code == 403
    payload = {"path": "notes/safe-origin.md", "content": "同源保存\n"}
    assert client.post("/api/documents", json=payload, headers={"Origin": "https://untrusted.example"}).status_code == 403
    assert client.post("/api/documents", json=payload, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/documents", content="无 JSON 类型").status_code == 415
    same_origin = client.post("/api/documents", json=payload, headers={"Origin": "http://127.0.0.1:52643"})
    assert same_origin.status_code == 201
