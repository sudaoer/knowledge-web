from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from knowledge_web.config import AppConfig
from knowledge_web.server import create_app


@pytest.fixture
def model_api(tmp_path: Path) -> Iterator[tuple[TestClient, Path, Path]]:
    root = tmp_path / "knowledge"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    config = AppConfig(root, tmp_path / "state", readonly_roots=[outside])
    with TestClient(create_app(config), base_url="http://127.0.0.1") as client:
        yield client, root, outside


def structure(model_id: str) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": model_id,
        "title": "示例模型",
        "version": "固定配置",
        "summary": "从图像生成特征。",
        "parameters": 768,
        "trainable_parameters": 0,
        "sources": [{"label": "来源", "reference": "已核对结构", "href": "../notes/source.md"}],
        "graphs": [
            {
                "id": "overview", "title": "前向总览",
                "nodes": [
                    {"id": "image", "label": "图像", "kind": "input", "shape": "[B,3,16,16]"},
                    {"id": "projection", "label": "投影", "kind": "module", "detail_graph": "projection-detail"},
                ],
                "edges": [{"source": "image", "target": "projection"}],
            },
            {
                "id": "projection-detail", "title": "投影细节",
                "nodes": [{"id": "convolution", "label": "卷积", "kind": "module", "parameter_count": 768}],
                "edges": [],
            },
        ],
    }


def write_structure(directory: Path, model_id: str) -> Path:
    directory.mkdir(exist_ok=True)
    path = directory / f"{model_id}.model.json"
    path.write_text(json.dumps(structure(model_id), ensure_ascii=False), encoding="utf-8")
    return path


def test_discovers_new_files_and_resolves_relative_links(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, _ = model_api
    assert client.get("/api/models").json() == {"models": [], "errors": []}
    assert client.get("/api/models/later-model").status_code == 404

    write_structure(root / "models", "later-model")
    write_structure(root / "models", "earlier-model")
    endpoint = "/api/models/later-model"
    listing = client.get("/api/models").json()
    assert [item["id"] for item in listing["models"]] == ["earlier-model", "later-model"]
    assert listing["errors"] == []
    assert listing["models"][0] == {
        "id": "earlier-model", "title": "示例模型", "version": "固定配置", "summary": "从图像生成特征。",
    }
    detail = client.get(endpoint)
    assert detail.status_code == 200, detail.text
    assert detail.headers["cache-control"] == "no-store"
    assert detail.json() == structure("later-model")
    assert client.post(endpoint, json=structure("later-model")).status_code == 405

    link = client.get("/api/resolve", params={"from": "notes/source.md", "href": "../models/later-model.model.json"})
    assert link.json() == {"kind": "model", "path": "models/later-model.model.json", "model_id": "later-model"}
    write_structure(root / "notes", "other-file")
    unrelated = client.get("/api/resolve", params={"from": "README.md", "href": "notes/other-file.model.json"})
    assert unrelated.json()["kind"] == "resource"


def test_invalid_model_files_leave_valid_entries_available(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, _ = model_api
    directory = root / "models"
    write_structure(directory, "valid")
    (directory / "broken.model.json").write_text("{", encoding="utf-8")
    mismatched = write_structure(directory, "renamed")
    mismatched.rename(directory / "name-mismatch.model.json")
    payload = structure("cycle")
    payload["graphs"][0]["edges"].append({"source": "projection", "target": "image"})
    (directory / "cycle.model.json").write_text(json.dumps(payload), encoding="utf-8")
    (directory / "not-a-structure.json").write_text("{", encoding="utf-8")
    write_structure(directory / "nested", "nested-model")
    catalog = client.get("/api/models").json()
    assert [item["id"] for item in catalog["models"]] == ["valid"]
    assert [item["id"] for item in catalog["errors"]] == ["broken", "cycle", "name-mismatch"]
    assert "JSON 格式无效" in catalog["errors"][0]["message"]
    assert "循环" in catalog["errors"][1]["message"]
    for name in ("broken", "cycle", "name-mismatch"):
        assert client.get(f"/api/models/{name}").status_code == 422
    assert client.get("/api/models/nested-model").status_code == 404


def test_validates_graph_references_and_counts(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, _ = model_api
    file = write_structure(root / "models", "invalid")

    def check(payload: dict[str, Any], message: str) -> None:
        file.write_text(json.dumps(payload), encoding="utf-8")
        response = client.get("/api/models/invalid")
        assert response.status_code == 422, response.text
        assert message in response.json()["detail"]

    payload = structure("invalid")
    payload["graphs"][0]["edges"][0]["target"] = "absent-node"
    check(payload, "不存在的节点")
    payload = structure("invalid")
    payload["graphs"][0]["nodes"][1]["detail_graph"] = "absent-graph"
    check(payload, "不存在的子图")
    payload["graphs"][0]["nodes"][1]["detail_graph"] = "overview"
    check(payload, "子图引用形成循环")
    del payload["graphs"][0]["nodes"][1]["detail_graph"]
    check(payload, "无法从总览打开")
    payload = structure("invalid")
    payload["graphs"][0]["nodes"][1]["id"] = "image"
    check(payload, "重复的节点标识")
    payload = structure("invalid")
    payload["trainable_parameters"] = 769
    check(payload, "可训练参数量超过总参数量")
    payload = structure("invalid")
    payload["schema_version"] = 3
    check(payload, "（schema_version）：当前支持整数版本 1 或 2")
    payload["schema_version"] = True
    check(payload, "（schema_version）：当前支持整数版本 1 或 2")
    payload = structure("invalid")
    del payload["title"]
    check(payload, "（title）：缺少必填字段")
    payload["title"] = "示例模型"
    payload["unknown"] = True
    check(payload, "（unknown）：未知字段")


def test_model_files_and_source_links_stay_in_knowledge_root(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, outside = model_api
    external = write_structure(outside, "external")
    directory = root / "models"
    directory.mkdir()
    (directory / external.name).symlink_to(external)
    assert client.get("/api/models/external").status_code == 403
    catalog = client.get("/api/models").json()
    assert catalog["models"] == [] and catalog["errors"][0]["id"] == "external"
    link = client.get("/api/resolve", params={"from": "README.md", "href": "models/external.model.json"})
    assert link.json()["kind"] == "resource"
    assert client.get("/api/models/..%5Coutside%5Cexternal").status_code == 404
    assert client.get("/api/models/..%2Foutside%2Fexternal").status_code == 404

    source = write_structure(directory, "source-link")
    for href in ("../../outside/external.model.json", "external.model.json", "//example.org/ref", "http://example.org/ref"):
        payload = structure("source-link")
        payload["sources"][0]["href"] = href
        source.write_text(json.dumps(payload), encoding="utf-8")
        response = client.get("/api/models/source-link")
        assert response.status_code == 422, response.text
        assert "来源链接" in response.json()["detail"]

    directory.rename(root / "old-models")
    directory.symlink_to(outside, target_is_directory=True)
    assert client.get("/api/models/external").status_code == 403
    assert client.get("/api/models").json() == {
        "models": [], "errors": [{"id": "", "message": "无法读取模型结构目录"}],
    }


def computation_structure(model_id: str) -> dict[str, Any]:
    def source(node_id: str, shape: list[int]) -> dict[str, object]:
        return {"id": node_id, "label": node_id, "kind": "input", "inputs": [], "outputs": [{"id": "value", "shape": shape.copy()}]}

    def sink(node_id: str) -> dict[str, object]:
        return {"id": node_id, "label": node_id, "kind": "output", "inputs": [{"id": "value"}], "outputs": []}

    def edge(source: str, source_port: str, target: str, target_port: str) -> dict[str, str]:
        return {"source": source, "source_port": source_port, "target": target, "target_port": target_port}

    features = [1, 3, 16, 16]
    mask = [1, 1, 16, 16]

    def inputs() -> list[dict[str, str]]:
        return [{"id": "x"}, {"id": "mask"}]

    def outputs() -> list[dict[str, object]]:
        return [{"id": "y", "shape": features.copy()}, {"id": "aux", "shape": mask.copy()}]

    return {
        **structure(model_id),
        "schema_version": 2,
        "graphs": [
            {
                "id": "overview", "title": "前向总览",
                "nodes": [
                    source("image", features),
                    source("content", mask),
                    {"id": "layer-1", "label": "第一层", "kind": "module", "inputs": inputs(), "outputs": outputs(),
                     "detail_graph": "layer", "state_prefix": "layers.0"},
                    {"id": "layer-2", "label": "第二层", "kind": "module", "inputs": inputs(), "outputs": outputs(),
                     "detail_graph": "layer", "state_prefix": "layers.1"},
                    sink("result"),
                ],
                "edges": [
                    edge("image", "value", "layer-1", "x"),
                    edge("content", "value", "layer-1", "mask"),
                    edge("layer-1", "y", "layer-2", "x"),
                    edge("layer-1", "aux", "layer-2", "mask"),
                    edge("layer-2", "y", "result", "value"),
                ],
            },
            {
                "id": "layer", "title": "层模板",
                "nodes": [
                    source("x", features),
                    source("mask", mask),
                    {
                        "id": "transform", "label": "掩码卷积", "kind": "module", "inputs": inputs(), "outputs": outputs(),
                        "state_prefix": "projection",
                        "operation": {
                            "expression": "y = Conv(x, W) × mask × scale；aux = mask",
                            "operands": [
                                {"symbol": "W", "state_key": "weight", "kind": "parameter", "shape": [3, 3, 1, 1]},
                                {"symbol": "scale", "state_key": "scale", "kind": "buffer", "shape": []},
                            ],
                        },
                    },
                    sink("y"),
                    sink("aux"),
                ],
                "edges": [
                    edge("x", "value", "transform", "x"),
                    edge("mask", "value", "transform", "mask"),
                    edge("transform", "y", "y", "value"),
                    edge("transform", "aux", "aux", "value"),
                ],
            },
        ],
    }


def test_computation_and_legacy_models_share_catalog(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, _ = model_api
    directory = root / "models"
    write_structure(directory, "legacy")
    model = computation_structure("computation")
    (directory / "computation.model.json").write_text(json.dumps(model), encoding="utf-8")

    catalog = client.get("/api/models").json()
    assert catalog["errors"] == []
    assert [entry["id"] for entry in catalog["models"]] == ["computation", "legacy"]
    response = client.get("/api/models/computation")
    assert response.status_code == 200, response.text
    assert response.json() == model
    assert client.get("/api/models/legacy").json() == structure("legacy")


def test_computation_ports_and_boundaries_must_match(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, _ = model_api
    file = write_structure(root / "models", "computation")

    def check(payload: dict[str, Any], message: str) -> None:
        file.write_text(json.dumps(payload), encoding="utf-8")
        response = client.get("/api/models/computation")
        assert response.status_code == 422, response.text
        assert message in response.json()["detail"]

    payload = computation_structure("computation")
    payload["graphs"][0]["edges"][0]["source_port"] = "missing"
    check(payload, "不存在的输出端口 image.missing")
    payload = computation_structure("computation")
    payload["graphs"][0]["edges"][0]["target_port"] = "missing"
    check(payload, "不存在的输入端口 layer-1.missing")
    payload = computation_structure("computation")
    payload["graphs"][0]["edges"].append(payload["graphs"][0]["edges"][0])
    check(payload, "输入端口 layer-1.x 有多个来源")
    payload = computation_structure("computation")
    del payload["graphs"][0]["edges"][0]
    check(payload, "输入端口 layer-1.x 没有来源")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][0]["outputs"][0]["shape"] = [1, 4, 16, 16]
    check(payload, "输入端口 x 张量形状不一致")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][2]["outputs"][0]["shape"] = [1, 4, 16, 16]
    check(payload, "输出端口 y 张量形状不一致")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][2]["outputs"].append({"id": "extra", "shape": []})
    check(payload, "输出端口不一致")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][2]["detail_graph"] = "overview"
    check(payload, "子图引用形成循环")


def test_computation_nodes_validate_kinds_and_operands(model_api: tuple[TestClient, Path, Path]) -> None:
    client, root, _ = model_api
    file = write_structure(root / "models", "computation")

    def check(payload: dict[str, Any], message: str) -> None:
        file.write_text(json.dumps(payload), encoding="utf-8")
        response = client.get("/api/models/computation")
        assert response.status_code == 422, response.text
        assert message in response.json()["detail"]

    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][0]["outputs"][0]["id"] = "image"
    check(payload, "输入边界节点 image 须有一个 value 输出端口")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][2]["inputs"].append({"id": "x"})
    check(payload, "节点 layer-1 含有重复的端口标识")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][2]["operation"] = {"expression": "y = x"}
    check(payload, "须指定一个子图或一个算子")
    payload = computation_structure("computation")
    payload["graphs"][0]["nodes"][2]["state_prefix"] = "layers.0."
    check(payload, "（graphs.0.nodes.2.state_prefix）：字段的类型、格式或取值无效")
    payload = computation_structure("computation")
    payload["graphs"][1]["nodes"][2]["operation"]["operands"][0]["shape"] = [0]
    check(payload, "（graphs.1.nodes.2.operation.operands.0.shape.0）：字段的类型、格式或取值无效")
    payload = computation_structure("computation")
    payload["graphs"][1]["nodes"][2]["operation"]["operands"][1]["symbol"] = "W"
    check(payload, "操作数的符号必须互不相同")
