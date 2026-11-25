"""直接读写 Markdown，并为本地链接提供受限的文件访问。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import tempfile
from datetime import date, datetime
from pathlib import Path
from threading import RLock
from typing import NotRequired, TypedDict, cast
from urllib.parse import unquote, urlsplit
from uuid import UUID

import yaml
from fastapi import HTTPException
from markdown_it import MarkdownIt
from markdown_it.token import Token

from .model_structures import MODEL_DIRECTORY, model_id_from_filename


type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]


class DocumentSummary(TypedDict):
    path: str
    title: str
    readonly: bool


class Document(TypedDict):
    path: str
    content: str
    revision: str
    readonly: bool
    metadata: dict[str, JsonValue]


class ResolvedLink(TypedDict):
    kind: str
    path: NotRequired[str]
    paper_id: NotRequired[str]
    model_id: NotRequired[str]
    annotation_id: NotRequired[str]
    language: NotRequired[str]
    anchor: NotRequired[str]
    href: NotRequired[str]
    message: NotRequired[str]


class DirectoryEntry(TypedDict):
    name: str
    path: str
    is_dir: bool


_MANUAL_ROOTS = frozenset({"notes", "knowledge", "projects", "inbox", "templates"})
_SENSITIVE_PARTS = frozenset({"secret", "secrets", "credential", "credentials"})
_PRIVATE_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx"})
_PRIVATE_NAMES = frozenset({"id_rsa", "id_ed25519", "id_dsa", "id_ecdsa"})
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_FRONTMATTER = re.compile(r"\A---(?:\r\n|\n|\r)(.*?)(?:\r\n|\n|\r)(?:---|\.\.\.)(?=\r\n|\n|\r|\Z)", re.DOTALL)
_TITLE = re.compile(r"^ {0,3}# +(.+?) *#* *$", re.MULTILINE)
_LOCKS: dict[Path, RLock] = {}
_LOCKS_GUARD = RLock()


def _file_lock(path: Path) -> RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(path, RLock())


def _revision(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _lf(content: str) -> str:
    return content.replace("\r\n", "\n").replace("\r", "\n")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(422, "文档不是有效的 UTF-8 文本") from error


def _encode(content: str, original: bytes | None) -> bytes:
    if original is None:
        return content.encode("utf-8")
    old_text = _decode(original)
    if _lf(content) == _lf(old_text):
        return original
    crlf_count = old_text.count("\r\n")
    bare_lf_count = old_text.count("\n") - crlf_count
    bare_cr_count = old_text.count("\r") - crlf_count
    newline = max(
        (("\n", bare_lf_count), ("\r\n", crlf_count), ("\r", bare_cr_count)),
        key=lambda entry: entry[1],
    )[0]
    encoded = _lf(content).replace("\n", newline).encode("utf-8")
    return (b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b"") + encoded


def _json_value(value: object, depth: int = 0) -> JsonValue:
    if depth > 20:
        return None
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_value(item, depth + 1) for item in cast(list[object], value)]
    if isinstance(value, dict):
        return {
            str(key): _json_value(item, depth + 1)
            for key, item in cast(dict[object, object], value).items()
        }
    return str(value)


def _metadata(content: str) -> dict[str, JsonValue]:
    frontmatter = _FRONTMATTER.match(content)
    if frontmatter is None:
        return {}
    try:
        value: object = yaml.safe_load(frontmatter.group(1))
    except yaml.YAMLError:
        return {}
    result = _json_value(value)
    return result if isinstance(result, dict) else {}


def _title(content: str, fallback: str) -> str:
    metadata = _metadata(content)
    value = metadata.get("标题") or metadata.get("title")
    if isinstance(value, str) and value.strip():
        return value.strip()
    heading = _TITLE.search(_FRONTMATTER.sub("", content, count=1))
    return heading.group(1).strip() if heading else fallback


def _links(tokens: list[Token]) -> list[str]:
    result: list[str] = []
    for token in tokens:
        if token.type == "link_open":
            href = token.attrGet("href")
            if isinstance(href, str) and href:
                result.append(href)
        if token.children:
            result.extend(_links(token.children))
    return result


class DocumentStore:
    def __init__(self, root: Path, readonly_roots: list[Path]) -> None:
        self.root = root.expanduser().resolve()
        self.readonly_roots = [path.expanduser().resolve() for path in readonly_roots]
        self._markdown = MarkdownIt("commonmark")

    @staticmethod
    def _sensitive(path: Path) -> bool:
        for component in path.parts:
            if component in {"", ".", "..", "/"}:
                continue
            lowered = component.lower()
            if component.startswith(".") or lowered.split(".", 1)[0] in _SENSITIVE_PARTS or lowered in _PRIVATE_NAMES:
                return True
        return path.suffix.lower() in _PRIVATE_SUFFIXES

    def _allowed(self, path: Path) -> bool:
        return path.is_relative_to(self.root) or any(
            path == allowed or (allowed.is_dir() and path.is_relative_to(allowed))
            for allowed in self.readonly_roots
        )

    def _path(self, raw: str, base: Path | None = None) -> Path:
        if "\\" in raw or any(ord(character) < 32 for character in raw):
            raise HTTPException(400, "文件路径包含无效字符")
        lexical = (base or self.root) / raw
        if self._sensitive(lexical):
            raise HTTPException(403, "禁止访问隐藏文件、凭据或私密文件")
        try:
            resolved = lexical.resolve()
        except (OSError, RuntimeError, ValueError) as error:
            raise HTTPException(400, "无法解析文件路径") from error
        if not self._allowed(resolved) or self._sensitive(resolved):
            raise HTTPException(403, "文件位置不在授权范围内")
        return resolved

    def _public_path(self, path: Path) -> str:
        return Path(os.path.relpath(path, self.root)).as_posix()

    def _writable(self, path: Path) -> bool:
        if not path.is_relative_to(self.root) or path.suffix.lower() != ".md":
            return False
        relative = path.relative_to(self.root)
        if relative.name == "AGENTS.md":
            return False
        return relative.as_posix() == "README.md" or (
            len(relative.parts) > 1 and relative.parts[0] in _MANUAL_ROOTS
        )

    def _write_path(self, raw: str) -> Path:
        path = self._path(raw)
        if not self._writable(path):
            raise HTTPException(403, "该文档为只读内容")
        lexical = self.root / raw
        if lexical.is_relative_to(self.root):
            current = self.root
            for part in lexical.relative_to(self.root).parts:
                current = current / part
                if current.is_symlink():
                    raise HTTPException(403, "不能通过符号链接写入文档")
        return path

    def _document(self, path: Path, data: bytes) -> Document:
        content = _decode(data)
        return {
            "path": self._public_path(path),
            "content": content,
            "revision": _revision(data),
            "readonly": not self._writable(path),
            "metadata": _metadata(content),
        }

    @staticmethod
    def _read_bytes(path: Path) -> bytes:
        try:
            if not path.is_file():
                raise HTTPException(404, "文档不存在")
            return path.read_bytes()
        except FileNotFoundError as error:
            raise HTTPException(404, "文档不存在") from error
        except OSError as error:
            raise HTTPException(403, "无法读取文档") from error

    def read(self, path: str) -> Document:
        resolved = self._path(path)
        if resolved.suffix.lower() != ".md":
            raise HTTPException(400, "文档必须是 Markdown 文件")
        return self._document(resolved, self._read_bytes(resolved))

    def list_documents(self) -> list[DocumentSummary]:
        result: list[DocumentSummary] = []
        seen: set[Path] = set()
        candidates: list[Path] = []
        for directory, names, files in os.walk(self.root):
            current = Path(directory)
            names[:] = [name for name in names if not self._sensitive(current / name) and current / name != self.root / "library"]
            candidates.extend(current / filename for filename in files if filename.lower().endswith(".md"))
        for path in sorted(candidates):
            try:
                resolved = self._path(str(path))
                if resolved in seen or resolved.is_relative_to(self.root / "library"):
                    continue
                document = self.read(str(resolved))
            except HTTPException:
                continue
            seen.add(resolved)
            result.append({
                "path": document["path"],
                "title": _title(document["content"], path.stem),
                "readonly": document["readonly"],
            })
        return result

    def templates(self) -> list[DocumentSummary]:
        return [
            document for document in self.list_documents()
            if document["path"].startswith("templates/")
            and Path(document["path"]).name not in {"README.md", "AGENTS.md"}
        ]

    @staticmethod
    def _check_name(relative: Path) -> None:
        directories = relative.parts[:-1]
        filename = relative.name
        valid_filename = filename in {"README.md", "AGENTS.md"} or (
            filename.endswith(".md") and _NAME.fullmatch(filename[:-3]) is not None
        )
        if not valid_filename or any(_NAME.fullmatch(part) is None for part in directories):
            raise HTTPException(422, "新文件和目录名称须使用小写英文、数字及连字符，文件扩展名须为 .md")

    def create(self, path: str, content: str) -> Document:
        resolved = self._write_path(path)
        self._check_name(resolved.relative_to(self.root))
        encoded = _encode(content, None)
        with _file_lock(resolved):
            if resolved.exists():
                raise HTTPException(409, "该文档已经存在")
            try:
                resolved.parent.mkdir(parents=True, exist_ok=True)
                self._atomic_write(resolved, encoded, None)
            except OSError as error:
                raise HTTPException(403, "无法创建文档，请检查目录权限") from error
        return self._document(resolved, encoded)

    def save(self, path: str, content: str, expected_revision: str | None) -> Document:
        resolved = self._write_path(path)
        if expected_revision is None:
            raise HTTPException(428, "保存文档必须携带 If-Match 版本号")
        expected = expected_revision.strip().removeprefix('"').removesuffix('"')
        with _file_lock(resolved):
            original = self._read_bytes(resolved)
            if _revision(original) != expected:
                raise HTTPException(412, "文件已被其他窗口或外部编辑器修改，请先核对差异")
            encoded = _encode(content, original)
            if encoded != original:
                try:
                    self._atomic_write(resolved, encoded, original)
                except OSError as error:
                    raise HTTPException(403, "无法保存文档，请检查目录权限") from error
            return self._document(resolved, encoded)

    def _atomic_write(self, path: Path, content: bytes, original: bytes | None) -> None:
        descriptor, temporary = tempfile.mkstemp(prefix=".knowledge-web-", dir=path.parent)
        temporary_path = Path(temporary)
        try:
            with os.fdopen(descriptor, "wb") as output:
                if original is not None:
                    os.fchmod(output.fileno(), stat.S_IMODE(path.stat().st_mode))
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            if self._path(str(path)) != path:
                raise HTTPException(403, "保存位置已发生变化，请重新打开文档")
            if original is None:
                try:
                    os.link(temporary_path, path)
                except FileExistsError as error:
                    raise HTTPException(409, "该文档已经存在") from error
            else:
                try:
                    current = path.read_bytes()
                except FileNotFoundError as error:
                    raise HTTPException(412, "文件已被外部编辑器删除，请先核对差异") from error
                if current != original:
                    raise HTTPException(412, "文件已被外部编辑器修改，请先核对差异")
                os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)

    def backlinks(self, path: str) -> list[DocumentSummary]:
        target = self._path(path)
        result: list[DocumentSummary] = []
        for summary in self.list_documents():
            if summary["path"] == self._public_path(target):
                continue
            try:
                content = self.read(summary["path"])["content"]
            except HTTPException:
                continue
            for href in _links(self._markdown.parse(content)):
                link = self.resolve_link(summary["path"], href)
                if link.get("path") == self._public_path(target):
                    result.append(summary)
                    break
        return result

    def _link_target(self, from_path: str, path: str) -> Path:
        source = self._path(from_path)
        base = source if source.is_dir() else source.parent
        return self._path(path, base)

    def resolve_link(self, from_path: str, href: str) -> ResolvedLink:
        try:
            parts = urlsplit(href.strip())
        except ValueError:
            return {"kind": "denied", "message": "链接格式无效"}
        if parts.scheme or parts.netloc:
            if parts.scheme.lower() in {"http", "https", "mailto", "zotero"} or (
                parts.netloc and not parts.scheme
            ):
                return {"kind": "external", "href": href}
            return {"kind": "denied", "message": "不支持此链接协议"}
        try:
            path = self._link_target(from_path, unquote(parts.path)) if parts.path else self._path(from_path)
        except HTTPException as error:
            return {"kind": "denied", "message": str(error.detail)}
        result: ResolvedLink = {"kind": "resource", "path": self._public_path(path)}
        if parts.fragment:
            result["anchor"] = unquote(parts.fragment)
        if not path.exists():
            result["kind"] = "missing"
            result["message"] = "链接的文件尚不存在"
        elif path.is_dir():
            result["kind"] = "directory"
        elif not path.is_file():
            result["kind"] = "denied"
            result["message"] = "不支持访问此类文件"
        elif (
            path.parent.parent == self.root / "library" / "papers"
            and path.name in {"paper.en.md", "paper.zh-CN.md"}
        ):
            result["kind"] = "paper"
            result["paper_id"] = path.parent.name
            result["language"] = "zh-CN" if path.name == "paper.zh-CN.md" else "en"
        elif path.parent == self.root / "annotations" and path.suffix == ".json":
            try:
                annotation_id = str(UUID(path.stem))
                payload: object = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                return result
            result["kind"] = "annotation"
            result["annotation_id"] = annotation_id
            if isinstance(payload, dict):
                paper_id = cast(dict[str, object], payload).get("paper_id")
                if isinstance(paper_id, str):
                    result["paper_id"] = paper_id
        elif path.parent == self.root / MODEL_DIRECTORY and (model_id := model_id_from_filename(path.name)) is not None:
            result["kind"] = "model"
            result["model_id"] = model_id
        elif path.suffix.lower() == ".md":
            result["kind"] = "document"
        return result

    def resource(self, from_path: str, path: str) -> Path:
        resolved = self._link_target(from_path, unquote(path))
        if not resolved.exists():
            raise HTTPException(404, "资源不存在")
        if not resolved.is_file() and not resolved.is_dir():
            raise HTTPException(403, "不支持访问此类文件")
        return resolved

    def directory_entries(self, path: Path) -> list[DirectoryEntry]:
        resolved = self._path(str(path))
        if not resolved.is_dir():
            raise HTTPException(400, "该资源不是目录")
        entries: list[DirectoryEntry] = []
        try:
            children = sorted(resolved.iterdir(), key=lambda child: (not child.is_dir(), child.name.lower()))
        except OSError as error:
            raise HTTPException(403, "无法读取目录") from error
        for child in children:
            try:
                authorized = self.resource(str(resolved), child.name)
            except HTTPException:
                continue
            entries.append({
                "name": child.name,
                "path": self._public_path(authorized),
                "is_dir": authorized.is_dir(),
            })
        return entries
