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
type StateKey = Annotated[str, Field(pattern=r"^[^./\\\s]+(?:\.[^./\\\s]+)*$")]
type TensorShape = list[Annotated[int, Field(gt=0)]]
type PortEndpoint = tuple[str, str]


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


class _ModelNode(_StructureRecord):
    id: StructureId
    label: str = Field(min_length=1)
    kind: Literal["input", "module", "output"]
    parameter_count: ParameterCount | None = None
    trainability: Literal["frozen", "trainable"] | None = None
    description: str | None = None
    detail_graph: StructureId | None = None


class ModelNode(_ModelNode):
    shape: str | None = None


class ModelEdge(_StructureRecord):
    source: StructureId
    target: StructureId
    label: str | None = None


class _ModelGraph[Node: _ModelNode, Edge: ModelEdge](_StructureRecord):
    id: StructureId
    title: str = Field(min_length=1)
    nodes: list[Node] = Field(min_length=1)
    edges: list[Edge]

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


class ModelGraph(_ModelGraph[ModelNode, ModelEdge]):
    pass


class ModelPort(_StructureRecord):
    id: StructureId
    label: str | None = None


class ModelOutputPort(ModelPort):
    shape: TensorShape


class ModelOperand(_StructureRecord):
    symbol: str = Field(min_length=1)
    state_key: StateKey
    kind: Literal["parameter", "buffer"]
    shape: TensorShape


class ModelOperation(_StructureRecord):
    expression: str = Field(min_length=1)
    operands: list[ModelOperand] | None = None

    @model_validator(mode="after")
    def validate_symbols(self) -> Self:
        if self.operands is not None and len({operand.symbol for operand in self.operands}) != len(self.operands):
            raise ValueError("操作数的符号必须互不相同")
        return self


class ModelNodeV2(_ModelNode):
    inputs: list[ModelPort]
    outputs: list[ModelOutputPort]
    state_prefix: StateKey | None = None
    operation: ModelOperation | None = None

    @model_validator(mode="after")
    def validate_node(self) -> Self:
        inputs = {port.id for port in self.inputs}
        outputs = {port.id for port in self.outputs}
        if len(inputs) != len(self.inputs) or len(outputs) != len(self.outputs):
            raise ValueError(f"节点 {self.id} 含有重复的端口标识")
        if self.kind == "module":
            if (self.detail_graph is None) == (self.operation is None):
                raise ValueError(f"模块节点 {self.id} 须指定一个子图或一个算子")
            return self
        if self.detail_graph is not None or self.operation is not None or self.state_prefix is not None:
            raise ValueError(f"边界节点 {self.id} 只声明数据端口")
        if self.kind == "input" and (inputs or outputs != {"value"}):
            raise ValueError(f"输入边界节点 {self.id} 须有一个 value 输出端口")
        if self.kind == "output" and (inputs != {"value"} or outputs):
            raise ValueError(f"输出边界节点 {self.id} 须有一个 value 输入端口")
        return self


class ModelEdgeV2(ModelEdge):
    source_port: StructureId
    target_port: StructureId


class ModelGraphV2(_ModelGraph[ModelNodeV2, ModelEdgeV2]):
    def incoming_shapes(self) -> dict[PortEndpoint, TensorShape]:
        inputs = {(node.id, port.id) for node in self.nodes for port in node.inputs}
        outputs = {(node.id, port.id): port.shape for node in self.nodes for port in node.outputs}
        incoming: dict[PortEndpoint, TensorShape] = {}
        for edge in self.edges:
            source = (edge.source, edge.source_port)
            target = (edge.target, edge.target_port)
            if source not in outputs:
                raise ValueError(f"图 {self.id} 的连线引用了不存在的输出端口 {'.'.join(source)}")
            if target not in inputs:
                raise ValueError(f"图 {self.id} 的连线引用了不存在的输入端口 {'.'.join(target)}")
            if target in incoming:
                raise ValueError(f"图 {self.id} 的输入端口 {'.'.join(target)} 有多个来源")
            incoming[target] = outputs[source]
        missing = inputs.difference(incoming)
        if missing:
            raise ValueError(f"图 {self.id} 的输入端口 {'.'.join(min(missing))} 没有来源")
        return incoming


class _ModelStructure[Graph: ModelGraph | ModelGraphV2](ModelSummary):
    parameters: ParameterCount
    trainable_parameters: ParameterCount | None = None
    sources: list[ModelSource]
    graphs: list[Graph]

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


class ModelStructureV1(_ModelStructure[ModelGraph]):
    schema_version: int = Field(ge=1, le=1)


class ModelStructureV2(_ModelStructure[ModelGraphV2]):
    schema_version: int = Field(ge=2, le=2)

    @model_validator(mode="after")
    def validate_ports(self) -> Self:
        incoming = {graph.id: graph.incoming_shapes() for graph in self.graphs}
        graph_inputs = {
            graph.id: {node.id: node.outputs[0].shape for node in graph.nodes if node.kind == "input"}
            for graph in self.graphs
        }
        graph_outputs = {
            graph.id: {node.id: incoming[graph.id][(node.id, "value")] for node in graph.nodes if node.kind == "output"}
            for graph in self.graphs
        }
        for graph in self.graphs:
            for node in graph.nodes:
                child = node.detail_graph
                if child is None:
                    continue
                prefix = f"图 {graph.id} 的节点 {node.id} 与子图 {child}"
                parent_inputs = {port.id: incoming[graph.id][(node.id, port.id)] for port in node.inputs}
                parent_outputs = {port.id: port.shape for port in node.outputs}
                directions = (
                    ("输入", parent_inputs, graph_inputs[child]),
                    ("输出", parent_outputs, graph_outputs[child]),
                )
                for direction, parent_ports, child_ports in directions:
                    if parent_ports.keys() != child_ports.keys():
                        raise ValueError(f"{prefix}的{direction}端口不一致")
                    for port_id, shape in parent_ports.items():
                        if shape != child_ports[port_id]:
                            raise ValueError(f"{prefix}的{direction}端口 {port_id} 张量形状不一致")
        return self


type ModelStructure = ModelStructureV1 | ModelStructureV2


class _ModelVersion(BaseModel):
    model_config = ConfigDict(strict=True)
    schema_version: int = Field(ge=1, le=2)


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
            version = _ModelVersion.model_validate_json(data).schema_version
            model_type = ModelStructureV1 if version == 1 else ModelStructureV2
            model = model_type.model_validate_json(data)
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
            if location == "schema_version" and issue["type"] != "missing":
                message = "当前支持整数版本 1 或 2"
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
