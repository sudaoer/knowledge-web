# 派生自 PDF2HTML，来源提交及 MIT 许可见 docs/pdf2html-provenance.md。
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PaperMetadata(StrictModel):
    title: str
    creators: list[str] = Field(default_factory=list)
    date: str = ""
    publication: str = ""
    doi: str = ""
    url: str = ""
    abstract: str = ""
    tags: list[str] = Field(default_factory=list)


class SourceReference(StrictModel):
    server_id: str = ""
    library_prefix: str
    item_key: str
    item_version: int
    attachment_key: str
    attachment_version: int
    original_path: str
    sha256: str




class Segment(StrictModel):
    id: str
    role: str
    source: str
    source_hash: str
    protected: list[str] = Field(default_factory=list)


class FigureMember(StrictModel):
    id: str
    asset: str
    label: str = ""
    page: int
    bbox: list[float] = Field(default_factory=list[float])


class DocumentBlock(StrictModel):
    id: str
    kind: str
    page: int
    level: int = 0
    subtype: str = ""
    source: str = ""
    segment_id: str = ""
    asset: str = ""
    caption_source: str = ""
    caption_segment_id: str = ""
    footnote_source: str = ""
    footnote_segment_id: str = ""
    bbox: list[float] = Field(default_factory=list[float])
    members: list[FigureMember] = Field(default_factory=list[FigureMember])
    layout: Literal["auto", "row", "column", "grid"] = "auto"
    extra: dict[str, JsonValue] = Field(default_factory=dict)


class DocumentNote(StrictModel):
    id: str
    kind: Literal["author_note", "copyright", "endnote"]
    marker: str = ""
    page: int
    source: str
    segment_id: str = ""
    url: str = ""
    bbox: list[float] = Field(default_factory=list[float])


class Document(StrictModel):
    schema_version: Literal[2] = 2
    job_id: str
    metadata: PaperMetadata
    source: SourceReference
    blocks: list[DocumentBlock]
    segments: list[Segment]
    front_matter_notes: list[DocumentNote] = Field(default_factory=list[DocumentNote])
    endnotes: list[DocumentNote] = Field(default_factory=list[DocumentNote])
    layout_info: dict[str, JsonValue] = Field(default_factory=dict)



class BundleLanguages(StrictModel):
    source: Literal["en"] = "en"
    target: Literal["zh-CN"] = "zh-CN"


class BundleTranslation(StrictModel):
    id: str
    source_hash: str
    target: str


class BundleArtifact(StrictModel):
    path: Literal["paper.en.md", "paper.zh-CN.md"]
    sha256: str
    size: int
    media_type: str = "text/markdown; charset=utf-8"


class BundleMedia(StrictModel):
    asset: str
    path: str
    sha256: str
    size: int
    media_type: str


class PaperBundle(StrictModel):
    schema_version: Literal[1] = 1
    bundle_revision: str
    paper_id: str
    job_id: str
    languages: BundleLanguages = Field(default_factory=BundleLanguages)
    document_sha256: str
    translations_sha256: str
    document: Document
    translations: list[BundleTranslation]
    artifacts: list[BundleArtifact]
    media: list[BundleMedia]
