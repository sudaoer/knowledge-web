"""读取并校验知识库中的模型结构。"""
from __future__ import annotations

import os
import re
import stat
from collections.abc import Generator
from contextlib import contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import unquote, urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


MODEL_DIRECTORY = "models"
MODEL_SUFFIX = ".model.json"
_ID_PATTERN = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_ID = re.compile(_ID_PATTERN)

type StructureId = Annotated[str, Field(pattern=rf"^{_ID_PATTERN}$")]
type ParameterCount = Annotated[int, Field(ge=0)]


def model_id_from_filename(name: str) -> str | None:
    if not name.endswith(MODEL_SUFFIX):
        return None
    model_id = name.removesuffix(MODEL_SUFFIX)
    return model_id if _ID.fullmatch(model_id) else None


class _StructureRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ModelSummary(_StructureRecord):
    id: StructureId
    title: str = Field(min_length=1)
    version: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class ModelSource(_StructureRecord):
    label: str = Field(min_length=1)
    reference: str = Field(min_length=1)
    href: str | None = None


class ModelNode(_StructureRecord):
    id: StructureId
    label: str = Field(min_length=1)
    kind: Literal["input", "module", "output"]
    shape: str | None = None
    parameter_count: ParameterCount | None = None
    trainability: Literal["frozen", "trainable"] | None = None
    description: str | None = None
    detail_graph: StructureId | None = None


class ModelEdge(_StructureRecord):
    source: StructureId
    target: StructureId
    label: str | None = None


class ModelGraph(_StructureRecord):
    id: StructureId
    title: str = Field(min_length=1)
    nodes: list[ModelNode] = Field(min_length=1)
    edges: list[ModelEdge]

    @model_validator(mode="after")
    def validate_edges(self) -> Self:
        node_ids = {node.id for node in self.nodes}
        if len(node_ids) != len(self.nodes):
            raise ValueError(f"图 {self.id} 含有重复的节点标识")
        order = TopologicalSorter[str]()
        for edge in self.edges:
            if edge.source not in node_ids or edge.target not in node_ids:
                raise ValueError(f"图 {self.id} 的连线引用了不存在的节点")
            order.add(edge.target, edge.source)
        try:
            order.prepare()
        except CycleError as error:
            raise ValueError(f"图 {self.id} 的连线形成循环") from error
        return self


class ModelStructure(ModelSummary):
    schema_version: int = Field(ge=1, le=1)
    parameters: ParameterCount
    trainable_parameters: ParameterCount | None = None
    sources: list[ModelSource]
    graphs: list[ModelGraph]

    @model_validator(mode="after")
    def validate_structure(self) -> Self:
        if self.trainable_parameters is not None and self.trainable_parameters > self.parameters:
            raise ValueError("可训练参数量超过总参数量")
        children = {
            graph.id: {node.detail_graph for node in graph.nodes if node.detail_graph is not None}
            for graph in self.graphs
        }
        if len(children) != len(self.graphs):
            raise ValueError("含有重复的图标识")
        if "overview" not in children:
            raise ValueError("缺少 overview 总览图")
        for graph_id, detail_ids in children.items():
            if detail_ids.difference(children):
                raise ValueError(f"图 {graph_id} 引用了不存在的子图")
        try:
            TopologicalSorter(children).prepare()
        except CycleError as error:
            raise ValueError("子图引用形成循环") from error
        reached: set[str] = set()
        pending = ["overview"]
        while pending:
            graph_id = pending.pop()
            if graph_id not in reached:
                reached.add(graph_id)
                pending.extend(children[graph_id])
        if len(reached) != len(children):
            raise ValueError("存在无法从总览打开的子图")
        return self


class ModelError(_StructureRecord):
    id: str
    message: str


class ModelCatalog(_StructureRecord):
    models: list[ModelSummary]
    errors: list[ModelError]


def _invalid_link_text(value: str) -> bool:
    return "\\" in value or any(ord(character) < 32 or ord(character) == 127 for character in value)


class ModelStructureStore:
    def __init__(self, knowledge_root: Path) -> None:
        self.root = knowledge_root.expanduser().resolve()
        self.directory = self.root / MODEL_DIRECTORY

    @contextmanager
    def _open_directory(self) -> Generator[int]:
        try:
            descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError as error:
            raise HTTPException(404, "模型结构目录不存在") from error
        except OSError as error:
            raise HTTPException(403, "无法读取模型结构目录") from error
        try:
            yield descriptor
        finally:
            os.close(descriptor)

    def _validate_href(self, href: str) -> None:
        if href != href.strip() or _invalid_link_text(href):
            raise ValueError("来源链接含有无效字符")
        try:
            parts = urlsplit(href)
        except ValueError as error:
            raise ValueError("来源链接格式无效") from error
        if parts.scheme == "https" and parts.hostname and parts.username is None:
            return
        path = unquote(parts.path)
        if parts.scheme or parts.netloc or not path or path.startswith("/") or _invalid_link_text(path):
            raise ValueError("来源链接须使用 HTTPS 或知识库相对路径")
        try:
            resolved = (self.directory / path).resolve()
        except (OSError, RuntimeError) as error:
            raise ValueError("无法解析来源链接") from error
        if not resolved.is_relative_to(self.root):
            raise ValueError("来源链接超出知识库")

    def _read(self, directory: int, model_id: str) -> ModelStructure:
        try:
            descriptor = os.open(
                f"{model_id}{MODEL_SUFFIX}", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory,
            )
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise HTTPException(403, "模型结构须为普通文件")
                data = stream.read()
        except FileNotFoundError as error:
            raise HTTPException(404, "模型结构文件不存在") from error
        except OSError as error:
            raise HTTPException(403, "无法读取模型结构文件") from error
        try:
            model = ModelStructure.model_validate_json(data)
            if model.id != model_id:
                raise ValueError("模型标识与文件名不一致")
            for source in model.sources:
                if source.href is not None:
                    self._validate_href(source.href)
        except ValidationError as error:
            issue = error.errors(include_url=False, include_input=False)[0]
            location = ".".join(map(str, issue["loc"])) or "结构"
            cause = issue.get("ctx", {}).get("error")
            message = str(cause) if isinstance(cause, ValueError) else {
                "json_invalid": "JSON 格式无效",
                "missing": "缺少必填字段",
                "extra_forbidden": "未知字段",
            }.get(issue["type"], "字段的类型、格式或取值无效")
            raise HTTPException(422, f"模型结构无效（{location}）：{message}") from error
        except ValueError as error:
            raise HTTPException(422, f"模型结构无效：{error}") from error
        return model

    def get(self, model_id: str) -> ModelStructure:
        if not _ID.fullmatch(model_id):
            raise HTTPException(404, "模型结构文件不存在")
        with self._open_directory() as directory:
            return self._read(directory, model_id)

    def list_models(self) -> ModelCatalog:
        models: list[ModelSummary] = []
        errors: list[ModelError] = []
        try:
            with self._open_directory() as directory:
                for filename in sorted(os.listdir(directory)):
                    model_id = model_id_from_filename(filename)
                    if model_id is None:
                        continue
                    try:
                        model = self._read(directory, model_id)
                        models.append(ModelSummary(id=model.id, title=model.title, version=model.version, summary=model.summary))
                    except HTTPException as error:
                        errors.append(ModelError(id=model_id, message=str(error.detail)))
        except HTTPException as error:
            if error.status_code != 404:
                errors.append(ModelError(id="", message=str(error.detail)))
        except OSError:
            errors.append(ModelError(id="", message="无法列出模型结构文件"))
        return ModelCatalog(models=models, errors=errors)
