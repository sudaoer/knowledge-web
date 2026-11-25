from __future__ import annotations

import json

import pytest
from playwright.sync_api import Locator, Page, expect

from test_browser import (
    BrowserScenario,
    assert_no_horizontal_overflow,
    browser_page as browser_page,
    browser_scenario as browser_scenario,
    chromium_browser as chromium_browser,
    open_appearance,
)

pytestmark = pytest.mark.browser


def write_model_examples(scenario: BrowserScenario) -> None:
    directory = scenario.root / "models"
    directory.mkdir()
    sources = [{"label": "来源笔记", "reference": "测试配置", "href": "../notes/papers/reading.md"}]
    input_node = {"id": "input", "label": "图像输入", "kind": "input", "shape": "[B,3,64,64]"}
    backbone = {
        "id": "backbone", "label": "图像骨干", "kind": "module", "shape": "[B,64,4,4]",
        "parameter_count": 100, "description": "从图像提取空间特征。", "detail_graph": "backbone",
    }
    features = {"id": "features", "label": "空间特征", "kind": "output", "shape": "[B,64,4,4]"}
    shared_graph = {
        "id": "backbone", "title": "骨干子图",
        "nodes": [input_node, {"id": "projection", "label": "投影", "kind": "module"}, features],
        "edges": [{"source": "input", "target": "projection"}, {"source": "projection", "target": "features"}],
    }
    model: dict[str, object] = {
        "schema_version": 1, "id": "sample-original", "title": "示例原版模型",
        "version": "示例版本", "summary": "用于验收的结构文件。", "parameters": 100, "sources": sources,
        "graphs": [{
            "id": "overview", "title": "前向总览", "nodes": [input_node, backbone, features],
            "edges": [{"source": "input", "target": "backbone"}, {"source": "backbone", "target": "features"}],
        }, shared_graph],
    }
    (directory / "sample-original.model.json").write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    model.update(id="sample-joint", title="示例双任务模型", parameters=120, trainable_parameters=20)
    model["graphs"] = [{
        "id": "overview", "title": "前向总览",
        "nodes": [
            input_node, {**backbone, "trainability": "frozen"},
            {"id": "heatmap", "label": "六点热图", "kind": "output", "shape": "[B,6,16,16]"},
            {"id": "logit", "label": "分类 logit", "kind": "output", "shape": "[B]"},
        ],
        "edges": [
            {"source": "input", "target": "backbone"},
            {"source": "backbone", "target": "heatmap"},
            {"source": "backbone", "target": "logit"},
        ],
    }, shared_graph]
    (directory / "sample-joint.model.json").write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    (scenario.root / "README.md").write_text(
        "# 学习仓库\n\n[查看双任务结构](models/sample-joint.model.json)\n", encoding="utf-8",
    )


def edge(source: str, source_port: str, target: str, target_port: str) -> dict[str, str]:
    return {"source": source, "source_port": source_port, "target": target, "target_port": target_port}


def tensor_input(node_id: str, label: str, shape: list[int]) -> dict[str, object]:
    return {
        "id": node_id, "label": label, "kind": "input",
        "inputs": [], "outputs": [{"id": "value", "shape": shape}],
    }


def tensor_output(node_id: str, label: str) -> dict[str, object]:
    return {
        "id": node_id, "label": label, "kind": "output", "inputs": [{"id": "value"}], "outputs": [],
    }


def repeated_block(index: int) -> dict[str, object]:
    return {
        "id": f"block-{index}", "label": f"处理块 {index}", "kind": "module", "detail_graph": "block",
        "state_prefix": f"blocks.{index - 1}", "inputs": [{"id": "x"}, {"id": "gate"}],
        "outputs": [{"id": "y", "shape": [4]}, {"id": "score", "shape": []}],
    }


def write_detailed_model(scenario: BrowserScenario) -> None:
    directory = scenario.root / "models"
    directory.mkdir()
    overview: dict[str, object] = {
        "id": "overview", "title": "数据总览",
        "nodes": [
            tensor_input("features", "输入特征", [4]), tensor_input("mask", "输入掩码", []),
            repeated_block(1), repeated_block(2), tensor_output("result", "结果特征"),
            tensor_output("summary", "分数"),
        ],
        "edges": [
            edge("features", "value", "block-1", "x"), edge("mask", "value", "block-1", "gate"),
            edge("block-1", "y", "block-2", "x"), edge("mask", "value", "block-2", "gate"),
            edge("block-2", "y", "result", "value"), edge("block-2", "score", "summary", "value"),
        ],
    }
    block: dict[str, object] = {
        "id": "block", "title": "处理块",
        "nodes": [
            tensor_input("x", "块输入", [4]), tensor_input("gate", "掩码输入", []),
            {
                "id": "affine", "label": "仿射模块", "kind": "module", "detail_graph": "affine",
                "state_prefix": "affine", "inputs": [{"id": "x"}], "outputs": [{"id": "y", "shape": [4]}],
            },
            {
                "id": "masking", "label": "掩码缩放", "kind": "module",
                "inputs": [{"id": "x"}, {"id": "gate"}], "outputs": [{"id": "y", "shape": [4]}],
                "operation": {"expression": "y = x * gate"},
            },
            {
                "id": "reduce", "label": "取均值", "kind": "module", "inputs": [{"id": "x"}],
                "outputs": [{"id": "y", "shape": []}], "operation": {"expression": "y = mean(x)"},
            },
            tensor_output("y", "块输出"), tensor_output("score", "块分数"),
        ],
        "edges": [
            edge("x", "value", "affine", "x"), edge("affine", "y", "masking", "x"),
            edge("gate", "value", "masking", "gate"), edge("masking", "y", "y", "value"),
            edge("masking", "y", "reduce", "x"), edge("reduce", "y", "score", "value"),
        ],
    }
    affine: dict[str, object] = {
        "id": "affine", "title": "仿射模块",
        "nodes": [
            tensor_input("x", "仿射输入", [4]),
            {
                "id": "linear", "label": "线性投影", "kind": "module",
                "inputs": [{"id": "x"}], "outputs": [{"id": "y", "shape": [4]}],
                "operation": {
                    "expression": "y = x @ W.T + b",
                    "operands": [
                        {"symbol": "W", "state_key": "weight", "shape": [4, 4], "kind": "parameter"},
                        {"symbol": "b", "state_key": "bias", "shape": [4], "kind": "parameter"},
                    ],
                },
            },
            tensor_output("y", "仿射输出"),
        ],
        "edges": [edge("x", "value", "linear", "x"), edge("linear", "y", "y", "value")],
    }
    model: dict[str, object] = {
        "schema_version": 2, "id": "sample-ports", "title": "具名端口示例", "version": "仿射示例",
        "summary": "测试同一模板的独立实例。", "parameters": 40, "sources": [],
        "graphs": [overview, block, affine],
    }
    (directory / "sample-ports.model.json").write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")


def model_node(canvas: Locator, node_id: str) -> Locator:
    return canvas.locator(f'[data-model-node-id="{node_id}"]')


def data_edge(canvas: Locator, source: str, target: str) -> Locator:
    return canvas.locator(f'[data-model-edge-source="{source}"][data-model-edge-target="{target}"]')


def canvas_geometry(canvas: Locator) -> object:
    return canvas.evaluate("""element => ({
        viewport: element.querySelector('.vue-flow__viewport').style.transform,
        nodes: [...element.querySelectorAll('.vue-flow__node')].map(node => {
            const {x, y, width, height} = node.getBoundingClientRect()
            return [node.dataset.id, node.style.transform, x, y, width, height]
        }),
        edges: [...element.querySelectorAll('.vue-flow__edge-path')].map(edge => [
            edge.dataset.modelEdgeSource, edge.dataset.modelEdgeSourcePort,
            edge.dataset.modelEdgeTarget, edge.dataset.modelEdgeTargetPort, edge.getAttribute('d'),
        ]),
    })""")


@pytest.mark.parametrize(("width", "height"), [(1440, 1000), (1024, 768)])
def test_model_browser_routes_and_graph(
    browser_scenario: BrowserScenario, browser_page: Page, width: int, height: int,
) -> None:
    scenario, page = browser_scenario, browser_page
    write_model_examples(scenario)
    page.set_viewport_size({"width": width, "height": height})
    page.goto(scenario.url)
    page.get_by_role("button", name="模型结构", exact=True).click()
    expect(page).to_have_url(f"{scenario.url}/?view=models")
    expect(page.get_by_role("button", name="示例原版模型")).to_be_visible()
    page.get_by_role("button", name="示例双任务模型").click()
    expect(page).to_have_url(f"{scenario.url}/?model=sample-joint")
    expect(page.get_by_role("heading", name="示例双任务模型", exact=True)).to_be_visible()

    canvas = page.locator(".model-canvas")
    expect(canvas.locator(".vue-flow__edge-path")).to_have_count(3)
    expect(canvas.get_by_role("button", name="六点热图", exact=True)).to_be_visible()
    expect(canvas.get_by_role("button", name="分类 logit", exact=True)).to_be_visible()
    canvas.get_by_role("button", name="图像骨干", exact=True).click()
    details = page.locator(".model-node-details")
    expect(details).to_contain_text("[64,4,4]")
    expect(details).to_contain_text("冻结")
    details.get_by_role("button", name="展开子图", exact=True).click()
    expect(canvas.get_by_role("button", name="投影", exact=True)).to_be_visible()
    expect(canvas.locator(".vue-flow__edge-path")).to_have_count(5)
    expect(canvas.get_by_role("button", name="六点热图", exact=True)).to_be_visible()
    details.get_by_role("button", name="折叠子图", exact=True).click()
    expect(canvas.locator(".vue-flow__edge-path")).to_have_count(3)

    zoom = page.locator(".model-zoom")
    page.get_by_role("button", name="适应画布", exact=True).click()
    fitted = zoom.inner_text()
    page.get_by_role("button", name="缩小", exact=True).click()
    expect(zoom).not_to_have_text(fitted)
    page.get_by_role("button", name="适应画布", exact=True).click()
    expect(zoom).to_have_text(fitted)
    assert_no_horizontal_overflow(page)

    page.get_by_label("切换模型", exact=True).select_option("sample-original")
    expect(page).to_have_url(f"{scenario.url}/?model=sample-original")
    expect(page.get_by_role("heading", name="示例原版模型", exact=True)).to_be_visible()
    page.reload()
    expect(canvas.get_by_role("button", name="空间特征", exact=True)).to_be_visible()
    page.go_back()
    expect(page).to_have_url(f"{scenario.url}/?model=sample-joint")
    expect(page.get_by_role("heading", name="示例双任务模型", exact=True)).to_be_visible()
    page.go_forward()
    expect(page.get_by_role("heading", name="示例原版模型", exact=True)).to_be_visible()

    dialog = open_appearance(page)
    dialog.get_by_role("button", name="深色", exact=True).click()
    dialog.get_by_role("button", name="关闭个性化设置", exact=True).click()
    expect(canvas.locator(".vue-flow__edge-path")).to_have_count(2)
    assert_no_horizontal_overflow(page)

    page.goto(f"{scenario.url}/?doc=README.md")
    page.get_by_role("link", name="查看双任务结构", exact=True).click()
    expect(page).to_have_url(f"{scenario.url}/?model=sample-joint")
    page.get_by_role("link", name="来源笔记").click()
    expect(page.locator(".markdown-document")).to_contain_text("这是浏览器验收的原始笔记。")


@pytest.mark.parametrize(("width", "height"), [(1440, 1000), (1024, 768)])
def test_model_ports_expand_inline_and_keep_canvas_on_selection(
    browser_scenario: BrowserScenario, browser_page: Page, width: int, height: int,
) -> None:
    scenario, page = browser_scenario, browser_page
    write_detailed_model(scenario)
    page.set_viewport_size({"width": width, "height": height})
    url = f"{scenario.url}/?model=sample-ports"
    page.goto(url)
    canvas = page.locator(".model-canvas")
    zoom = page.locator(".model-zoom")
    fit = page.get_by_role("button", name="适应画布", exact=True)
    first = model_node(canvas, "block-1")
    second = model_node(canvas, "block-2")
    expect(first).to_be_visible()
    expect(second).to_be_visible()
    fit.click()
    fitted_zoom = zoom.inner_text()
    expand_first = first.get_by_role("button", name="展开 处理块 1", exact=True)
    before = expand_first.bounding_box()
    expand_first.press("Enter")
    affine_first = model_node(canvas, "block-1/affine")
    expect(affine_first).to_be_visible()
    expect(data_edge(canvas, "features", "block-1/x")).to_have_count(1)
    expect(data_edge(canvas, "mask", "block-1/gate")).to_have_count(1)
    expect(data_edge(canvas, "block-1/y", "block-2")).to_have_count(1)
    expect(canvas).to_have_count(1)
    expect(zoom).to_have_text(fitted_zoom)
    after = first.get_by_role("button", name="折叠 处理块 1", exact=True).bounding_box()
    assert before and after
    assert abs(before["x"] - after["x"]) < 5 and abs(before["y"] - after["y"]) < 5
    expect(page).to_have_url(url)
    fit.click()

    second.get_by_role("button", name="展开 处理块 2", exact=True).click()
    affine_second = model_node(canvas, "block-2/affine")
    expect(affine_second).to_be_visible()
    expect(affine_first).to_be_visible()
    expect(data_edge(canvas, "block-1/y", "block-2/x")).to_have_count(1)
    expect(data_edge(canvas, "block-2/score", "summary")).to_have_count(1)
    fit.click()
    affine_first.get_by_role("button", name="展开 仿射模块", exact=True).click()
    linear_first = model_node(canvas, "block-1/affine/linear")
    expect(linear_first).to_be_visible()
    expect(data_edge(canvas, "block-1/x", "block-1/affine/x")).to_have_count(1)
    fit.click()
    affine_second.get_by_role("button", name="展开 仿射模块", exact=True).click()
    linear_second = model_node(canvas, "block-2/affine/linear")
    expect(linear_second).to_be_visible()
    expect(data_edge(canvas, "block-2/x", "block-2/affine/x")).to_have_count(1)
    fit.click()
    zoom_before_selection = zoom.inner_text()
    page.get_by_role("button", name="缩小", exact=True).click()
    expect(zoom).not_to_have_text(zoom_before_selection)
    expect(canvas).to_have_attribute("aria-busy", "false")
    before_selection = canvas_geometry(canvas)

    details = page.locator(".model-node-details")
    affine_first.get_by_role("button", name="仿射模块", exact=True).click()
    expect(details).to_contain_text("blocks.0.affine")
    expect(canvas).to_have_attribute("aria-busy", "false")
    assert canvas_geometry(canvas) == before_selection

    linear_first.get_by_role("button", name="线性投影", exact=True).click()
    expect(details.locator(".model-operation-expression")).to_have_text("y = x @ W.T + b")
    expect(details.locator(".model-operand-key")).to_have_text(["blocks.0.affine.weight", "blocks.0.affine.bias"])
    expect(canvas).to_have_attribute("aria-busy", "false")
    assert canvas_geometry(canvas) == before_selection

    linear_second.get_by_role("button", name="线性投影", exact=True).click()
    expect(details.locator(".model-operand-key")).to_have_text(["blocks.1.affine.weight", "blocks.1.affine.bias"])
    expect(canvas).to_have_attribute("aria-busy", "false")
    assert canvas_geometry(canvas) == before_selection

    fit.click()
    second.get_by_role("button", name="折叠 处理块 2", exact=True).click()
    expect(linear_second).to_have_count(0)
    expect(details.locator(".model-operand-key")).to_have_count(0)
    expect(linear_first).to_be_visible()
    expect(data_edge(canvas, "block-1/y", "block-2")).to_have_count(1)
    assert_no_horizontal_overflow(page)
