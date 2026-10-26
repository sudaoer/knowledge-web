# 派生自 PDF2HTML，来源提交及 MIT 许可见 docs/pdf2html-provenance.md。
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

from markdown_it import MarkdownIt
from pydantic import ValidationError

from .paper_models import BundleArtifact, BundleMedia, Document, DocumentBlock, PaperBundle, Segment

BUNDLE_SCHEMA_VERSION = 1
SAFE_ATTRIBUTE = re.compile(r"^[A-Za-z0-9_.:-]+$")
ALGORITHM_MATH_PATTERN = re.compile(
    r"\$\$.*?\$\$|(?<!\\)\$[^$\n]+?\$|\\\(.*?\\\)|\\\[.*?\\\]"
)
EQUATION_TAG_COMMAND = re.compile(r"(?<!\\)\\tag(?P<star>\*)?(?![A-Za-z])")


def is_front_matter_duplicate(block: DocumentBlock) -> bool:
    return str(block.extra.get("front_matter_role") or "") in {
        "document_title", "abstract_heading", "abstract_body"
    }


def canonical_json_bytes(payload: object) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


class BundleError(ValueError):
    """论文格式不符合规范。"""


@dataclass(frozen=True)
class _EquationParts:
    body: str
    label: str | None = None
    starred: bool = False
    invalid_tag: bool = False


def _latex_group(value: str, start: int) -> tuple[str, int] | None:
    if start >= len(value) or value[start] != "{":
        return None
    depth = 0
    index = start
    while index < len(value):
        character = value[index]
        if character == "\\" and index + 1 < len(value) and value[index + 1] in "{}":
            index += 2
            continue
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return value[start + 1 : index], index
        index += 1
    return None


def _strip_equation_delimiters(value: str) -> str:
    stripped = value.strip()
    for opening, closing in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)")):
        if stripped.startswith(opening) and stripped.endswith(closing):
            return stripped[len(opening) : -len(closing)].strip()
    return stripped


def _latex_depths(value: str) -> list[int]:
    """Return brace depth before each character, ignoring escaped literal braces."""
    depths: list[int] = []
    depth = 0
    index = 0
    while index < len(value):
        depths.append(depth)
        character = value[index]
        if character == "\\" and index + 1 < len(value) and value[index + 1] in "{}\\":
            index += 1
            depths.append(depth)
        elif character == "{":
            depth += 1
        elif character == "}":
            depth = max(0, depth - 1)
        index += 1
    return depths


def _parse_equation(value: str) -> _EquationParts:
    body = _strip_equation_delimiters(value)
    commands = list(EQUATION_TAG_COMMAND.finditer(body))
    if not commands:
        return _EquationParts(body=body)

    depths = _latex_depths(body)
    if len(commands) != 1 or depths[commands[0].start()] != 0:
        return _EquationParts(body=body, invalid_tag=True)

    command = commands[0]
    group_start = command.end()
    while group_start < len(body) and body[group_start].isspace():
        group_start += 1
    group = _latex_group(body, group_start)
    if group is None:
        return _EquationParts(body=body, invalid_tag=True)

    label, group_end = group
    formula = body[: command.start()].rstrip()
    if body[group_end + 1 :].strip() or not formula or not label.strip():
        return _EquationParts(body=body, invalid_tag=True)
    return _EquationParts(
        body=formula,
        label=label.strip(),
        starred=command.group("star") is not None,
    )


def _attribute(value: str, *, label: str) -> str:
    if not SAFE_ATTRIBUTE.fullmatch(value):
        raise BundleError(f"Unsafe {label}: {value!r}")
    return html.escape(value, quote=True)




def _segment_marker(segment: Segment | None) -> str:
    if segment is None:
        return ""
    return (
        f'<!-- pdf2html:segment id="{_attribute(segment.id, label="segment ID")}"'
        f' role="{_attribute(segment.role, label="segment role")}"'
        f' source_hash="{_attribute(segment.source_hash, label="source hash")}" -->\n'
    )


def _frontmatter(
    document: Document,
    *,
    language: str,
    title: str,
    paper_id: str,
    revision: str,
    document_sha256: str,
) -> str:
    values: list[tuple[str, Any]] = [
        ("schema_version", BUNDLE_SCHEMA_VERSION),
        ("bundle_revision", revision),
        ("paper_id", paper_id),
        ("job_id", document.job_id),
        ("language", language),
        ("title", title),
        ("creators", document.metadata.creators),
        ("date", document.metadata.date),
        ("publication", document.metadata.publication),
        ("doi", document.metadata.doi),
        ("source_sha256", document.source.sha256),
        ("document_sha256", document_sha256),
    ]
    lines = ["---"]
    for key, value in values:
        rendered = canonical_json_bytes(value).decode("utf-8").rstrip("\n")
        lines.append(f"{key}: {rendered}")
    lines.extend(("---", ""))
    return "\n".join(lines)


def _translated(
    source: str,
    segment_id: str,
    *,
    language: str,
    translations: dict[str, str],
) -> str:
    if language == "zh-CN" and segment_id:
        return translations[segment_id]
    return source


def render_algorithm_markdown(value: str) -> str:
    lines: list[str] = []
    for line in value.splitlines():
        content = line.lstrip(" \t")
        indent = len(line[: len(line) - len(content)].expandtabs(4))
        parts: list[str] = []
        cursor = 0
        for match in ALGORITHM_MATH_PATTERN.finditer(content):
            parts.extend((html.escape(content[cursor : match.start()], quote=False), match[0]))
            cursor = match.end()
        parts.append(html.escape(content[cursor:], quote=False))
        escaped = "".join(parts)
        if re.match(
            r"^(?:#{1,6}(?=[ \t]|$)|[*+\-](?=[ \t]|$)|`{3,}|~{3,})", escaped
        ) or re.fullmatch(
            r"(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,}|[=\-]+[ \t]*", escaped
        ):
            escaped = "\\" + escaped
        escaped = re.sub(r"^(\d{1,9})([.)])(?=[ \t]|$)", r"\1\\\2", escaped)
        lines.append(f"> {'&nbsp;' * indent}{escaped or '&nbsp;'}")
    return "\\\n".join(lines) + "\n\n"


def render_bundle_markdown(
    document: Document,
    translations: dict[str, str],
    *,
    language: Literal["en", "zh-CN"],
    paper_id: str,
    revision: str,
    document_sha256: str,
    media_mapping: dict[str, str],
) -> str:
    segments = {segment.id: segment for segment in document.segments}
    title = _translated(
        document.metadata.title,
        "meta.title",
        language=language,
        translations=translations,
    )
    chunks = [
        _frontmatter(
            document,
            language=language,
            title=title,
            paper_id=paper_id,
            revision=revision,
            document_sha256=document_sha256,
        ),
        _segment_marker(segments.get("meta.title")),
        f"# {title}\n\n",
    ]
    if document.metadata.abstract:
        abstract = _translated(
            document.metadata.abstract,
            "meta.abstract",
            language=language,
            translations=translations,
        )
        if language == "en":
            normalized = re.sub(r"(?<![ \t]) (?=\n)", "", abstract)
            segment = segments.get("meta.abstract")
            if normalized != abstract and (
                segment is None or all(token in normalized for token in segment.protected)
            ):
                parser = MarkdownIt("commonmark", {"html": True, "linkify": False})
                parser.enable("table")
                if parser.render(normalized) == parser.render(abstract):
                    abstract = normalized
        chunks.extend(
            (
                '<a id="abstract"></a>\n',
                _segment_marker(segments.get("meta.abstract")),
                f"## {'摘要' if language == 'zh-CN' else 'Abstract'}\n\n{abstract}\n\n",
            )
        )

    for note in document.front_matter_notes:
        value = _translated(
            note.source,
            note.segment_id,
            language=language,
            translations=translations,
        )
        chunks.extend(
            (
                '<!-- pdf2html:note '
                f'id="{_attribute(note.id, label="note ID")}" '
                f'kind="{note.kind}" page="{note.page + 1}" -->\n',
                _segment_marker(segments.get(note.segment_id)),
                f"{value}\n\n",
            )
        )

    for block in document.blocks:
        if is_front_matter_duplicate(block):
            continue
        block_id = _attribute(block.id, label="block ID")
        kind = _attribute(block.kind, label="block kind")
        chunks.extend(
            (
                f'<!-- pdf2html:block id="{block_id}" kind="{kind}" page="{block.page + 1}" -->\n',
                f'<a id="block-{block_id}"></a>\n',
                _segment_marker(segments.get(block.segment_id)),
            )
        )
        value = _translated(
            block.source,
            block.segment_id,
            language=language,
            translations=translations,
        )
        if block.kind == "heading":
            chunks.append(f"{'#' * min(max(block.level, 1), 6)} {value}\n\n")
        elif block.kind == "equation":
            chunks.append(f"$$\n{block.source}\n$$\n\n")
        elif block.kind == "code":
            chunks.append(f"````text\n{block.source}\n````\n\n")
        elif block.kind == "algorithm":
            chunks.append(render_algorithm_markdown(value))
        elif block.kind == "figure_group":
            for member in block.members:
                chunks.append(
                    f"![{member.label or member.id}]({media_mapping[member.asset]})\n\n"
                )
        elif block.kind in {"figure", "table"} and block.asset:
            chunks.append(f"![{block.id}]({media_mapping[block.asset]})\n\n")
            if block.kind == "table" and value:
                chunks.append(f"{value}\n\n")
        elif value:
            chunks.append(f"{value}\n\n")

        if block.caption_source:
            chunks.append(_segment_marker(segments.get(block.caption_segment_id)))
            caption = _translated(
                block.caption_source,
                block.caption_segment_id,
                language=language,
                translations=translations,
            )
            chunks.append(f"{caption}\n\n")
        if block.footnote_source:
            chunks.append(_segment_marker(segments.get(block.footnote_segment_id)))
            footnote = _translated(
                block.footnote_source,
                block.footnote_segment_id,
                language=language,
                translations=translations,
            )
            chunks.append(f"{footnote}\n\n")
        chunks.append(f'<!-- pdf2html:end-block id="{block_id}" -->\n\n')

    if document.endnotes:
        chunks.append("## Notes\n\n")
    for note in document.endnotes:
        value = note.url or _translated(
            note.source,
            note.segment_id,
            language=language,
            translations=translations,
        )
        chunks.extend(
            (
                '<!-- pdf2html:note '
                f'id="{_attribute(note.id, label="note ID")}" '
                f'kind="{note.kind}" page="{note.page + 1}" -->\n',
                _segment_marker(segments.get(note.segment_id)),
                f"{note.marker}. {value}\n\n",
            )
        )
    return "".join(chunks).rstrip() + "\n"


REVISION_PATTERN = re.compile(r"^sha256:[0-9a-f]{64}$")
MEDIA_PATH_PATTERN = re.compile(r"^media/[0-9a-f]{64}\.(?:gif|jpg|png|webp)$")
BLOCK_PATTERN = re.compile(
    r'<!-- pdf2html:block id="([A-Za-z0-9_.:-]+)" '
    r'kind="([A-Za-z0-9_.:-]+)" page="([1-9][0-9]*)" -->'
)
END_BLOCK_PATTERN = re.compile(
    r'<!-- pdf2html:end-block id="([A-Za-z0-9_.:-]+)" -->'
)
SEGMENT_PATTERN = re.compile(
    r'<!-- pdf2html:segment id="([A-Za-z0-9_.:-]+)" '
    r'role="([A-Za-z0-9_.:-]+)" source_hash="([0-9a-f]{64})" -->'
)
ANCHOR_PATTERN = re.compile(r'<a id="block-([A-Za-z0-9_.:-]+)"></a>')
IMAGE_PATTERN = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
SAFE_HTML_PATTERN = re.compile(
    r"^(?:<!-- pdf2html:[\s\S]*?-->|<a id=\"(?:abstract|block-[A-Za-z0-9_.:-]+)\"></a>|"
    r"</?(?:sup|sub)>|<br\s*/?>)\s*$"
)
TABLE_TAGS = {"table", "thead", "tbody", "tfoot", "tr", "th", "td"}


class _SafeTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.safe = True
        self.stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in TABLE_TAGS:
            self.safe = False
            return
        for name, value in attrs:
            if name not in {"colspan", "rowspan"} or not (value or "").isdigit():
                self.safe = False
        self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack.pop() != tag:
            self.safe = False

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.safe = False

    def handle_comment(self, data: str) -> None:
        self.safe = False


def _safe_raw_html(value: str) -> bool:
    if SAFE_HTML_PATTERN.fullmatch(value):
        return True
    if not value.lstrip().lower().startswith("<table"):
        return False
    parser = _SafeTableParser()
    parser.feed(value)
    parser.close()
    return parser.safe and not parser.stack


class BundleVerificationError(RuntimeError):
    """A generated Markdown bundle failed deterministic verification."""


def _sha256(content: bytes) -> str:
    import hashlib

    return hashlib.sha256(content).hexdigest()


def _safe_member_path(paper_dir: Path, value: str) -> Path | None:
    if not value or "\\" in value or ":" in value:
        return None
    relative = PurePosixPath(value)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        return None
    candidate = paper_dir.joinpath(*relative.parts)
    resolved = candidate.resolve()
    try:
        resolved.relative_to(paper_dir.resolve())
    except ValueError:
        return None
    return candidate


def _validate_frontmatter(
    text: str,
    *,
    artifact: BundleArtifact,
    bundle: PaperBundle,
    errors: list[str],
) -> None:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        errors.append(f"{artifact.path} has no frontmatter opening delimiter.")
        return
    try:
        closing = lines.index("---", 1)
    except ValueError:
        errors.append(f"{artifact.path} has no frontmatter closing delimiter.")
        return
    parsed: dict[str, Any] = {}
    for line in lines[1:closing]:
        key, separator, raw = line.partition(": ")
        if not separator or key in parsed:
            errors.append(f"{artifact.path} has malformed frontmatter: {line!r}")
            continue
        try:
            parsed[key] = json.loads(raw)
        except json.JSONDecodeError:
            errors.append(f"{artifact.path} has invalid frontmatter JSON for {key}.")
    expected_language = "en" if artifact.path == "paper.en.md" else "zh-CN"
    expected = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "bundle_revision": bundle.bundle_revision,
        "paper_id": bundle.paper_id,
        "job_id": bundle.job_id,
        "language": expected_language,
        "source_sha256": bundle.document.source.sha256,
        "document_sha256": bundle.document_sha256,
    }
    for key, value in expected.items():
        if parsed.get(key) != value:
            errors.append(f"{artifact.path} frontmatter {key} does not match the bundle.")


def _validate_markdown_ast(
    text: str,
    *,
    artifact: BundleArtifact,
    bundle: PaperBundle,
    errors: list[str],
) -> None:
    block_ids = [
        block.id for block in bundle.document.blocks if not is_front_matter_duplicate(block)
    ]
    marked_blocks = [match[0] for match in BLOCK_PATTERN.findall(text)]
    ended_blocks = END_BLOCK_PATTERN.findall(text)
    anchors = ANCHOR_PATTERN.findall(text)
    if marked_blocks != block_ids:
        errors.append(f"{artifact.path} block markers do not match Document order.")
    if ended_blocks != block_ids:
        errors.append(f"{artifact.path} end-block markers do not match Document order.")
    if anchors != block_ids:
        errors.append(f"{artifact.path} block anchors do not match Document order.")

    expected_segments = {segment.id: segment for segment in bundle.document.segments}
    marked_segments = SEGMENT_PATTERN.findall(text)
    if len(marked_segments) != len(expected_segments):
        errors.append(f"{artifact.path} does not contain exactly one marker per segment.")
    for segment_id, role, source_hash in marked_segments:
        segment = expected_segments.get(segment_id)
        if segment is None:
            errors.append(f"{artifact.path} contains unknown segment {segment_id}.")
        elif (segment.role, segment.source_hash) != (role, source_hash):
            errors.append(f"{artifact.path} segment marker changed for {segment_id}.")
    if len({item[0] for item in marked_segments}) != len(marked_segments):
        errors.append(f"{artifact.path} contains duplicate segment markers.")

    allowed_media = {item.path for item in bundle.media}
    referenced_media = set(IMAGE_PATTERN.findall(text))
    if not referenced_media.issubset(allowed_media):
        errors.append(f"{artifact.path} references media outside the bundle manifest.")
    expected_references = {
        item.path
        for item in bundle.media
        if any(
            item.asset == asset
            for block in bundle.document.blocks
            for asset in [block.asset, *(member.asset for member in block.members)]
        )
    }
    if referenced_media != expected_references:
        errors.append(f"{artifact.path} does not reference every document media artifact.")

    parser = MarkdownIt("commonmark", {"html": True, "linkify": False})
    parser.enable("table")
    for token in parser.parse(text):
        if token.type in {"html_block", "html_inline"} and not _safe_raw_html(token.content):
            errors.append(f"{artifact.path} contains unsafe raw HTML in its Markdown AST.")
            break


def _validate_media(
    paper_dir: Path,
    media: list[BundleMedia],
    errors: list[str],
) -> None:
    expected_files: set[str] = set()
    records_by_path: dict[str, tuple[str, int, str]] = {}
    for item in media:
        if not MEDIA_PATH_PATTERN.fullmatch(item.path):
            errors.append(f"Invalid bundle media path: {item.path}")
            continue
        filename_digest = PurePosixPath(item.path).stem
        if filename_digest != item.sha256:
            errors.append(f"Media filename hash does not match its record: {item.path}")
        candidate = _safe_member_path(paper_dir, item.path)
        if candidate is None:
            errors.append(f"Unsafe bundle media path: {item.path}")
            continue
        expected_files.add(item.path)
        record = (item.sha256, item.size, item.media_type)
        previous = records_by_path.setdefault(item.path, record)
        if previous != record:
            errors.append(f"Conflicting bundle media records: {item.path}")
        if not candidate.is_file() or candidate.is_symlink():
            errors.append(f"Bundle media is missing or a symlink: {item.path}")
            continue
        if candidate.stat().st_size != item.size or hash_file(candidate) != item.sha256:
            errors.append(f"Bundle media hash or size changed: {item.path}")
    media_dir = paper_dir / "media"
    actual_files: set[str] = (
        {path.relative_to(paper_dir).as_posix() for path in media_dir.iterdir() if path.is_file()}
        if media_dir.is_dir()
        else set()
    )
    if actual_files != expected_files:
        errors.append("Bundle media directory does not exactly match paper.json.")


def _validate_document(bundle: PaperBundle, errors: list[str]) -> None:
    document = bundle.document
    if document.job_id != bundle.job_id:
        errors.append("论文与正文任务标识不一致")
    if not re.fullmatch(r"[0-9a-f]{64}", document.source.sha256):
        errors.append("源 PDF 哈希无效")
    for segment in document.segments:
        if _sha256(segment.source.encode("utf-8")) != segment.source_hash:
            errors.append(f"原文片段哈希不一致：{segment.id}")
    segment_sources = {segment.id: segment.source for segment in document.segments}
    source_fields: list[tuple[str, str]] = [("meta.title", document.metadata.title)]
    if document.metadata.abstract:
        source_fields.append(("meta.abstract", document.metadata.abstract))
    source_fields.extend(
        (segment_id, source)
        for block in document.blocks
        for segment_id, source in (
            (block.segment_id, block.source),
            (block.caption_segment_id, block.caption_source),
            (block.footnote_segment_id, block.footnote_source),
        )
        if segment_id
    )
    source_fields.extend(
        (note.segment_id, note.source)
        for note in [*document.front_matter_notes, *document.endnotes]
        if note.segment_id
    )
    if any(segment_sources.get(identifier) != source.strip() for identifier, source in source_fields):
        errors.append("原文片段与引用字段不一致")
    referenced_assets = {
        asset
        for block in document.blocks
        for asset in [block.asset, *(member.asset for member in block.members)]
        if asset
    }
    registered_assets = [entry.asset for entry in bundle.media]
    if referenced_assets != set(registered_assets) or len(registered_assets) != len(set(registered_assets)):
        errors.append("媒体登记与正文引用不一致")
    block_ids = [block.id for block in document.blocks]
    segment_ids = [segment.id for segment in document.segments]
    note_ids = [note.id for note in [*document.front_matter_notes, *document.endnotes]]
    if len(block_ids) != len(set(block_ids)):
        errors.append("Document block IDs are not unique.")
    if len(segment_ids) != len(set(segment_ids)):
        errors.append("Document segment IDs are not unique.")
    if len(note_ids) != len(set(note_ids)):
        errors.append("Document note IDs are not unique.")
    referenced_segments: list[str] = []
    member_ids: list[str] = []
    for block in document.blocks:
        referenced_segments.extend(
            value
            for value in (
                block.segment_id,
                block.caption_segment_id,
                block.footnote_segment_id,
            )
            if value
        )
        if block.kind == "figure" and not block.asset:
            errors.append(f"Figure {block.id} has no media asset.")
        if block.kind == "heading":
            if not 1 <= block.level <= 6:
                errors.append(f"Heading {block.id} has invalid level {block.level}.")
            if block.extra.get("heading_ambiguous"):
                errors.append(f"Heading {block.id} has unresolved hierarchy.")
        elif block.level != 0:
            errors.append(f"Non-heading block {block.id} retains level {block.level}.")
        if block.kind == "figure_group":
            labels = [member.label.casefold() for member in block.members]
            expected = [f"({chr(ord('a') + index)})" for index in range(len(labels))]
            if len(block.members) < 2 or not block.caption_source.strip():
                errors.append(f"Figure group {block.id} is incomplete.")
            if labels != expected or len(labels) != len(set(labels)):
                errors.append(f"Figure group {block.id} has invalid member labels.")
            if any(not member.asset or member.page != block.page for member in block.members):
                errors.append(f"Figure group {block.id} has invalid media members.")
            member_ids.extend(member.id for member in block.members)
    referenced_segments.extend(
        note.segment_id
        for note in [*document.front_matter_notes, *document.endnotes]
        if note.segment_id
    )
    referenced_segments.extend(
        segment_id
        for segment_id in ("meta.title", "meta.abstract")
        if segment_id in set(segment_ids)
    )
    if len(member_ids) != len(set(member_ids)):
        errors.append("Figure member IDs are not unique.")
    previous_level = 1
    for block in document.blocks:
        if block.kind != "heading" or is_front_matter_duplicate(block):
            continue
        if block.level == 1:
            errors.append(f"Body heading {block.id} improperly uses level 1.")
        if block.level > previous_level + 1:
            errors.append(
                f"Heading {block.id} jumps from level {previous_level} to {block.level}."
            )
        previous_level = block.level
    if sorted(referenced_segments) != sorted(segment_ids):
        errors.append("Document segment references are incomplete or duplicated.")


def verify_bundle(bundle_path: Path) -> PaperBundle:
    errors: list[str] = []
    try:
        bundle = PaperBundle.model_validate(read_json(bundle_path))
    except (OSError, ValueError, ValidationError) as exc:
        raise BundleVerificationError(f"Invalid paper.json: {exc}") from exc
    paper_dir = bundle_path.parent
    if bundle_path.name != "paper.json" or paper_dir.name != bundle.paper_id:
        errors.append("paper.json is not stored under its declared paper ID.")
    if not REVISION_PATTERN.fullmatch(bundle.bundle_revision):
        errors.append("Bundle revision is not a SHA-256 revision.")

    document_payload = bundle.document.model_dump(mode="json")
    translation_payload = [item.model_dump(mode="json") for item in bundle.translations]
    if _sha256(canonical_json_bytes(document_payload)) != bundle.document_sha256:
        errors.append("Document hash does not match paper.json.")
    if _sha256(canonical_json_bytes(translation_payload)) != bundle.translations_sha256:
        errors.append("Translation hash does not match paper.json.")
    revision_seed = {
        "schema_version": bundle.schema_version,
        "document": document_payload,
        "translations": translation_payload,
        "media": [item.model_dump(mode="json") for item in bundle.media],
    }
    expected_revision = f"sha256:{_sha256(canonical_json_bytes(revision_seed))}"
    if bundle.bundle_revision != expected_revision:
        errors.append("Bundle revision does not match its canonical content.")

    _validate_document(bundle, errors)

    segments = bundle.document.segments
    if [entry.id for entry in bundle.translations] != [segment.id for segment in segments]:
        errors.append("Bundle translations do not match Document segment order.")
    for segment, translation in zip(segments, bundle.translations, strict=False):
        if translation.source_hash != segment.source_hash:
            errors.append(f"Translation source hash changed for {segment.id}.")
        if not translation.target.strip():
            errors.append(f"Translation target is empty for {segment.id}.")
        for token in segment.protected:
            if translation.target.count(token) != segment.source.count(token):
                errors.append(f"Translation changed protected token counts for {segment.id}.")
    for block in bundle.document.blocks:
        if block.kind == "equation" and _parse_equation(block.source).invalid_tag:
            errors.append(f"Equation {block.id} has an invalid tag command.")

    _validate_media(paper_dir, bundle.media, errors)
    translations = {entry.id: entry.target for entry in bundle.translations}
    mapping = {item.asset: item.path for item in bundle.media}
    artifacts_by_path = {artifact.path: artifact for artifact in bundle.artifacts}
    if len(bundle.artifacts) != 2 or set(artifacts_by_path) != {
        "paper.en.md",
        "paper.zh-CN.md",
    }:
        errors.append("Bundle must declare exactly the two Markdown artifacts.")
    for name, language in (("paper.en.md", "en"), ("paper.zh-CN.md", "zh-CN")):
        artifact = artifacts_by_path.get(name)
        if artifact is None:
            continue
        candidate = _safe_member_path(paper_dir, name)
        if candidate is None or not candidate.is_file() or candidate.is_symlink():
            errors.append(f"Bundle artifact is missing or unsafe: {name}")
            continue
        content = candidate.read_bytes()
        if len(content) != artifact.size or _sha256(content) != artifact.sha256:
            errors.append(f"Bundle artifact hash or size changed: {name}")
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"Bundle artifact is not UTF-8: {name}")
            continue
        _validate_frontmatter(text, artifact=artifact, bundle=bundle, errors=errors)
        _validate_markdown_ast(text, artifact=artifact, bundle=bundle, errors=errors)
        expected = render_bundle_markdown(
            bundle.document,
            translations,
            language=cast(Literal["en", "zh-CN"], language),
            paper_id=bundle.paper_id,
            revision=bundle.bundle_revision,
            document_sha256=bundle.document_sha256,
            media_mapping=mapping,
        )
        if text != expected:
            errors.append(f"{name} is not the canonical rendering of paper.json.")

    if errors:
        raise BundleVerificationError("; ".join(errors))
    return bundle
