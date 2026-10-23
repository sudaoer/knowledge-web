"""批注的持久化格式与接口输入。"""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceIdentity(StrictModel):
    library_prefix: str = Field(min_length=1, max_length=256)
    item_key: str = Field(min_length=1, max_length=128)
    attachment_key: str = Field(min_length=1, max_length=128)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class AnnotationTarget(StrictModel):
    selector_version: Literal[1] = 1
    kind: Literal["text", "block"]
    block_id: str = Field(min_length=1, max_length=512)
    field: Literal["source", "caption", "footnote", "meta.title", "meta.abstract", "note"]
    language: Literal["en", "zh-CN"]
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    exact: str = Field(max_length=200_000)
    prefix: str = Field(default="", max_length=2048)
    suffix: str = Field(default="", max_length=2048)
    start: int = Field(ge=0)
    end: int = Field(ge=0)

    @model_validator(mode="after")
    def check_range(self) -> AnnotationTarget:
        if self.end < self.start:
            raise ValueError("批注结束位置不能早于开始位置")
        if self.kind == "text" and (not self.exact or self.end == self.start):
            raise ValueError("文字批注必须包含选区")
        return self


class Annotation(StrictModel):
    schema_version: Literal[1] = 1
    id: str
    paper_id: str = Field(min_length=1, max_length=512)
    bundle_revision: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    source: SourceIdentity
    targets: list[AnnotationTarget] = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=200_000)
    color: Literal["yellow", "green", "blue", "pink"] = "yellow"
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @field_validator("id")
    @classmethod
    def canonical_uuid(cls, value: str) -> str:
        parsed = UUID(value)
        if str(parsed) != value:
            raise ValueError("批注标识必须为规范小写 UUID")
        return value


class ContentInput(StrictModel):
    content: str = Field(max_length=10_000_000)


class CreateDocumentInput(ContentInput):
    path: str = Field(min_length=1, max_length=2048)


class SessionInput(StrictModel):
    password: str = Field(min_length=1, max_length=1024)
