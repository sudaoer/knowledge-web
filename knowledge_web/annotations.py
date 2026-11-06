"""每条批注独立保存，文件内容为唯一权威数据。"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any, TypedDict, cast
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError

from .models import Annotation, SourceIdentity
from .papers import PaperStore


class AnnotationRecord(TypedDict):
    annotation: dict[str, Any]
    revision: str


type SourceIndex = dict[tuple[str, str, str], list[tuple[str, str]]]


def source_key(source: SourceIdentity) -> tuple[str, str, str]:
    return source.library_prefix, source.item_key, source.attachment_key


def resolve_paper_id(annotation: Annotation, sources: SourceIndex) -> str:
    matches = sources.get(source_key(annotation.source), [])
    exact = [paper_id for paper_id, digest in matches if digest == annotation.source.sha256]
    if len(exact) == 1:
        return exact[0]
    return matches[0][0] if len(matches) == 1 else annotation.paper_id


def identity_from_bundle(bundle: dict[str, Any]) -> SourceIdentity:
    source = bundle["document"]["source"]
    return SourceIdentity.model_validate({key: source[key] for key in SourceIdentity.model_fields})


def expected_revision(value: str | None) -> str:
    if not value:
        raise HTTPException(428, "保存前必须提供文件版本")
    return value.strip('"')


class AnnotationStore:
    def __init__(self, root: Path, papers: PaperStore) -> None:
        self.root = root.resolve()
        self.directory = self.root / "annotations"
        self.papers = papers
        self.lock = threading.RLock()

    def _path(self, annotation_id: str) -> Path:
        try:
            if str(UUID(annotation_id)) != annotation_id:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(400, "批注标识无效") from exc
        path = self.directory / f"{annotation_id}.json"
        if self.directory.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise HTTPException(403, "批注路径超出知识库")
        return path

    def read(self, annotation_id: str) -> AnnotationRecord:
        with self.lock:
            path = self._path(annotation_id)
            try:
                raw = path.read_bytes()
                value = Annotation.model_validate_json(raw)
            except FileNotFoundError as exc:
                raise HTTPException(404, "批注不存在") from exc
            except (ValueError, ValidationError) as exc:
                raise HTTPException(409, f"批注文件格式错误：{path.name}") from exc
            if value.id != annotation_id:
                raise HTTPException(409, "批注文件标识与文件名不一致")
            return {"annotation": value.model_dump(mode="json"), "revision": hashlib.sha256(raw).hexdigest()}

    def list(self, paper_id: str | None = None) -> list[AnnotationRecord]:
        with self.lock:
            source = identity_from_bundle(self.papers.get(paper_id)) if paper_id else None
            if not self.directory.exists():
                return []
            if self.directory.is_symlink():
                raise HTTPException(403, "批注目录不能为符号链接")
            records: list[AnnotationRecord] = []
            for path in sorted(self.directory.glob("*.json")):
                record = self.read(path.stem)
                annotation = Annotation.model_validate(record["annotation"])
                # 同一条目替换源 PDF 后，旧批注仍须在待定位列表可见。
                same_item = source is not None and all(
                    getattr(annotation.source, key) == getattr(source, key)
                    for key in ("library_prefix", "item_key", "attachment_key")
                )
                if source is None or same_item or annotation.paper_id == paper_id:
                    records.append(record)
            return records

    def _validate_source(self, annotation: Annotation) -> None:
        bundle = self.papers.get(annotation.paper_id)
        if bundle["bundle_revision"] != annotation.bundle_revision:
            raise HTTPException(409, "论文已更新，请重新加载后确认批注位置")
        if identity_from_bundle(bundle) != annotation.source:
            raise HTTPException(409, "批注的源 PDF 与当前论文不一致")
        document = cast(dict[str, Any], bundle["document"])
        valid = {"meta.title", "meta.abstract"}
        for group in ("blocks", "front_matter_notes", "endnotes"):
            for block in cast(list[dict[str, Any]], document.get(group, [])):
                valid.add(str(block["id"]))
        if any(target.block_id not in valid for target in annotation.targets):
            raise HTTPException(422, "批注目标不属于当前论文")

    def current_paper_id(self, annotation: Annotation) -> str:
        sources: SourceIndex = {}
        for paper in self.papers.list_papers()["papers"]:
            paper_id = paper["paper_id"]
            source = identity_from_bundle(self.papers.get(paper_id))
            sources.setdefault(source_key(source), []).append((paper_id, source.sha256))
        return resolve_paper_id(annotation, sources)

    def save(self, annotation: Annotation, revision: str | None = None, *, create: bool = False) -> AnnotationRecord:
        with self.lock:
            path = self._path(annotation.id)
            expected: str | None = None
            if create:
                if path.exists():
                    raise HTTPException(409, "批注标识已存在")
                self._validate_source(annotation)
            else:
                expected = expected_revision(revision)
                old = self.read(annotation.id)
                if old["revision"] != expected:
                    raise HTTPException(412, "批注已在其他页面修改，请保留当前编辑并核对最新版本")
                previous = Annotation.model_validate(old["annotation"])
                if annotation.created_at != previous.created_at:
                    raise HTTPException(422, "不能修改批注创建时间")
                if any(getattr(previous, key) != getattr(annotation, key)
                       for key in ("source", "targets", "paper_id", "bundle_revision")):
                    self._validate_source(annotation)
            self.directory.mkdir(parents=True, exist_ok=True)
            raw = (json.dumps(annotation.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n").encode()
            temporary = self.directory / f".{annotation.id}.{secrets.token_hex(8)}.tmp"
            try:
                with temporary.open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                if create:
                    try:
                        os.link(temporary, path)
                    except FileExistsError as exc:
                        raise HTTPException(409, "批注标识已存在") from exc
                else:
                    if self.read(annotation.id)["revision"] != expected:
                        raise HTTPException(412, "批注在保存期间发生外部变化，请重新加载")
                    os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
            return self.read(annotation.id)

    def delete(self, annotation_id: str, revision: str | None) -> None:
        with self.lock:
            expected = expected_revision(revision)
            if self.read(annotation_id)["revision"] != expected:
                raise HTTPException(412, "批注已变化，请重新加载")
            self._path(annotation_id).unlink()
