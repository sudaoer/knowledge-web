from __future__ import annotations

import json

import pytest
from playwright.sync_api import Page, expect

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
    expect(details).to_contain_text("[B,64,4,4]")
    expect(details).to_contain_text("冻结")
    details.get_by_role("button", name="查看子图", exact=True).click()
    expect(canvas.get_by_role("button", name="投影", exact=True)).to_be_visible()
    expect(canvas.locator(".vue-flow__edge-path")).to_have_count(2)
    page.get_by_role("button", name="返回上一级", exact=True).click()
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
