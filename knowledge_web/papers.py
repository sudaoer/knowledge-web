from __future__ import annotations

import copy
import platform
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict, cast
from urllib.parse import unquote, urlparse

import httpx
from fastapi import HTTPException
from pydantic import JsonValue

from .paper_models import PaperBundle, SourceReference
from .vendor_paper import BundleVerificationError, hash_file, verify_bundle

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
_LIBRARY = re.compile(r"(?:users|groups)/[0-9]+")
_KEY = re.compile(r"[23456789A-HJ-NP-Z]{8}")
_ZOTERO_API = "http://localhost:23119/api"


class PaperSummary(TypedDict):
    paper_id: str
    title: str
    title_zh: str
    creators: list[str]
    date: str
    doi: str
    tags: list[str]
    bundle_revision: str


class PaperError(TypedDict):
    paper_id: str
    message: str


class PaperList(TypedDict):
    papers: list[PaperSummary]
    errors: list[PaperError]


class PdfStatus(TypedDict):
    available: bool
    reason: NotRequired[str]
    sha256: NotRequired[str]


@dataclass(frozen=True)
class _Snapshot:
    bundle: PaperBundle
    payload: dict[str, JsonValue]
    signatures: dict[str, tuple[int, int, int, int, int]]
    media_names: frozenset[str]


def _member(root: Path, relative: str) -> Path:
    if not relative or "\\" in relative or ":" in relative or "\x00" in relative:
        raise ValueError("文件路径不安全")
    parts = relative.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("文件路径不安全")
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("论文文件不能是符号链接")
    if not current.resolve().is_relative_to(root):
        raise ValueError("文件超出论文目录")
    return current


def _signature(path: Path) -> tuple[int, int, int, int, int]:
    stat = path.stat()
    if not path.is_file():
        raise ValueError("论文文件不存在")
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _media_names(directory: Path) -> frozenset[str]:
    media = _member(directory, "media")
    if not media.exists():
        return frozenset()
    if not media.is_dir():
        raise ValueError("论文媒体目录无效")
    names: set[str] = set()
    for path in media.iterdir():
        if path.is_symlink() or not path.is_file():
            raise ValueError("论文媒体目录包含未登记目录或链接")
        names.add(path.relative_to(directory).as_posix())
    return frozenset(names)


def _is_wsl() -> bool:
    return "microsoft" in platform.release().lower()


def file_url_to_path(value: str) -> Path:
    parsed = urlparse(value)
    if parsed.scheme != "file" or parsed.netloc not in {"", "localhost"}:
        raise HTTPException(503, "Zotero 返回了无效的本地附件地址")
    decoded = unquote(parsed.path)
    if "\x00" in decoded or parsed.query or parsed.fragment:
        raise HTTPException(503, "Zotero 返回了无效的本地附件地址")
    if re.match(r"^/[A-Za-z]:/", decoded):
        if _is_wsl():
            path = Path("/mnt") / decoded[1].lower() / decoded[4:]
        else:
            path = Path(decoded[1:])
    else:
        path = Path(decoded)
    if not path.is_absolute():
        raise HTTPException(503, "Zotero 附件地址不是本机绝对路径")
    return path


class PaperStore:
    """校验后读取 PDF2HTML bundle，并提供只读原 PDF。"""

    def __init__(self, root: Path, pdf2html_root: Path | None = None) -> None:
        self.root = root.resolve()
        self.pdf2html_root = pdf2html_root.resolve() if pdf2html_root else None
        self._snapshots: dict[str, _Snapshot] = {}
        self._lock = threading.RLock()

    def _paper_directory(self, paper_id: str) -> Path:
        if not _ID.fullmatch(paper_id) or paper_id in {".", ".."}:
            raise HTTPException(400, "论文标识无效")
        try:
            directory = _member(self.root, f"library/papers/{paper_id}")
        except (OSError, ValueError) as exc:
            raise HTTPException(403, "论文目录不在授权范围内") from exc
        if not directory.is_dir():
            raise HTTPException(404, "论文不存在")
        return directory

    @staticmethod
    def _signatures(directory: Path, names: list[str]) -> dict[str, tuple[int, int, int, int, int]]:
        return {name: _signature(_member(directory, name)) for name in names}

    def _load(self, paper_id: str) -> _Snapshot:
        with self._lock:
            directory = self._paper_directory(paper_id)
            previous = self._snapshots.get(paper_id)
            if previous:
                try:
                    current = self._signatures(directory, list(previous.signatures))
                    if current == previous.signatures and _media_names(directory) == previous.media_names:
                        return previous
                except (OSError, ValueError):
                    pass
            for attempt in range(3):
                try:
                    manifest = _member(directory, "paper.json")
                    before = _signature(manifest)
                    bundle = PaperBundle.model_validate_json(manifest.read_bytes())
                    names = ["paper.json", *(item.path for item in bundle.artifacts), *(item.path for item in bundle.media)]
                    signatures = self._signatures(directory, names)
                    media_names = _media_names(directory)
                    verified = verify_bundle(manifest)
                    if before != signatures["paper.json"] or signatures != self._signatures(directory, names):
                        raise ValueError("论文文件正在变化")
                    if bundle != verified or media_names != _media_names(directory):
                        raise ValueError("论文版本正在变化")
                    result = _Snapshot(
                        bundle=verified,
                        payload=cast(dict[str, JsonValue], verified.model_dump(mode="json")),
                        signatures=signatures,
                        media_names=media_names,
                    )
                    self._snapshots[paper_id] = result
                    return result
                except (OSError, ValueError, KeyError, BundleVerificationError) as exc:
                    if attempt == 2:
                        raise HTTPException(503, "论文正在更新或文件校验未通过，请稍后重试") from exc
                    time.sleep(0.03)
            raise HTTPException(503, "论文暂时不可用")

    def get(self, paper_id: str) -> dict[str, JsonValue]:
        return copy.deepcopy(self._load(paper_id).payload)

    def list_papers(self) -> PaperList:
        papers: list[PaperSummary] = []
        errors: list[PaperError] = []
        try:
            directory = _member(self.root, "library/papers")
            entries = sorted(directory.iterdir()) if directory.is_dir() else []
        except (OSError, ValueError):
            return {"papers": [], "errors": [{"paper_id": "", "message": "论文目录不可读取"}]}
        for entry in entries:
            if not entry.is_dir() and not entry.is_symlink():
                continue
            try:
                bundle = self._load(entry.name).bundle
                metadata = bundle.document.metadata
                title_zh = next((item.target for item in bundle.translations if item.id == "meta.title"), metadata.title)
                papers.append({
                    "paper_id": bundle.paper_id,
                    "title": metadata.title,
                    "title_zh": title_zh,
                    "creators": list(metadata.creators),
                    "date": metadata.date,
                    "doi": metadata.doi,
                    "tags": list(metadata.tags),
                    "bundle_revision": bundle.bundle_revision,
                })
            except HTTPException as exc:
                errors.append({"paper_id": entry.name, "message": str(exc.detail)})
        return {"papers": papers, "errors": errors}

    def asset(self, paper_id: str, asset_path: str) -> Path:
        bundle = self._load(paper_id).bundle
        records = [*bundle.artifacts, *bundle.media]
        record = next((item for item in records if item.path == asset_path), None)
        if record is None:
            raise HTTPException(404, "论文资源未在清单中登记")
        try:
            path = _member(self._paper_directory(paper_id), asset_path)
            if path.stat().st_size != record.size or hash_file(path) != record.sha256:
                raise ValueError("论文资源已变化")
        except (OSError, ValueError) as exc:
            raise HTTPException(503, "论文资源正在更新，请稍后重试") from exc
        return path

    @staticmethod
    def _validated_pdf(path: Path, expected_sha256: str) -> Path:
        try:
            before = _signature(path)
            with path.open("rb") as stream:
                header = stream.read(1024)
            if b"%PDF-" not in header:
                raise HTTPException(503, "源文件不是有效的 PDF")
            if hash_file(path) != expected_sha256:
                raise HTTPException(503, "源 PDF 哈希与论文来源记录不一致")
            if before != _signature(path):
                raise HTTPException(503, "源 PDF 正在变化，请稍后重试")
        except OSError as exc:
            raise HTTPException(503, "源 PDF 文件不可读取") from exc
        return path

    @staticmethod
    def _zotero_pdf(source: SourceReference) -> Path:
        if not _LIBRARY.fullmatch(source.library_prefix) or not _KEY.fullmatch(source.attachment_key):
            raise HTTPException(503, "论文缺少有效的 Zotero 附件身份")
        url = f"{_ZOTERO_API}/{source.library_prefix}/items/{source.attachment_key}/file/view/url"
        try:
            with httpx.Client(
                timeout=3.0,
                follow_redirects=False,
                trust_env=False,
                headers={"Zotero-Allowed-Request": "1", "Zotero-API-Version": "3"},
            ) as client:
                response = client.get(url)
                if response.status_code == 404:
                    raise HTTPException(404, "Zotero 附件尚未下载到本机")
                if response.status_code == 403:
                    raise HTTPException(503, "请在 Zotero 高级设置中启用本地 API")
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(503, "未找到本地 PDF，Zotero 本地 API 暂不可用") from exc
        path = file_url_to_path(response.text.strip())
        if not path.is_file():
            raise HTTPException(404, "Zotero 附件文件不存在，请下载附件并确认磁盘已挂载")
        return path

    def pdf(self, paper_id: str) -> Path:
        bundle = self._load(paper_id).bundle
        source = bundle.document.source
        if not _ID.fullmatch(bundle.job_id):
            raise HTTPException(503, "论文任务标识无效")
        if self.pdf2html_root is not None:
            try:
                candidate = _member(self.pdf2html_root, f".work/jobs/{bundle.job_id}/source.pdf")
                if candidate.exists():
                    return self._validated_pdf(candidate, source.sha256)
            except (OSError, ValueError) as exc:
                raise HTTPException(503, "PDF2HTML 源 PDF 路径不可读取") from exc
        return self._validated_pdf(self._zotero_pdf(source), source.sha256)

    def pdf_status(self, paper_id: str) -> PdfStatus:
        bundle = self._load(paper_id).bundle
        try:
            self.pdf(paper_id)
        except HTTPException as exc:
            return {"available": False, "reason": str(exc.detail)}
        return {"available": True, "sha256": bundle.document.source.sha256}
