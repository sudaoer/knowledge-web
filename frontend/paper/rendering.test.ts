// 改编自 PDF2HTML frontend/rendering.test.ts，提交 1c8c344476fc26bca4aa61ddebb56a514cff1733。
// Copyright (c) 2026 sudaoer；MIT 许可全文见 ./LICENSE.pdf2html。
import { describe, expect, it } from "vitest";

import { renderAlgorithm, renderEquation, renderRich } from "./rendering";

describe("安全正文渲染", () => {
  it("算法逐行保留缩进和空行，渲染公式并保留原始编号", () => {
    const container = document.createElement("div");
    container.innerHTML = renderAlgorithm("Algorithm 1\nfor $t=1$ do\n    7. Update $x_t$\n\t# Done\n\nend for");
    const lines = container.querySelectorAll<HTMLElement>(".algorithm-line");
    expect(lines).toHaveLength(6);
    expect(lines[2].style.paddingInlineStart).toBe("4ch");
    expect(lines[3].style.paddingInlineStart).toBe("4ch");
    expect(lines[2].textContent).toContain("7. Update");
    expect(lines[3].textContent).toBe("# Done");
    expect(lines[4].querySelector("br")).not.toBeNull();
    expect(container.querySelectorAll(".katex")).toHaveLength(2);
    expect(container.querySelector("pre, code, ol, h1, .katex-error")).toBeNull();
  });

  it("算法正文不执行原始 HTML", () => {
    const container = document.createElement("div");
    container.innerHTML = renderAlgorithm('<img src="x" onerror="alert(1)">\n    $x$');
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain('<img src="x" onerror="alert(1)">');
    expect(container.querySelector("[data-math]")?.getAttribute("data-math")).toBe("x");
  });

  it("渲染数学公式并拒绝源 HTML", () => {
    const output = renderRich("Value is $x^2$. <script>alert(1)</script>");
    expect(output).toContain("katex");
    expect(output).not.toContain("<script>");
  });

  it("渲染作者上标和正文下标", () => {
    const container = document.createElement("div");
    container.innerHTML = renderRich(
      "Yuzhe Liu<sup>†∗</sup>, Zhijie Liu<sup>‡∗</sup>, " +
        "Zhanyong Tang<sup>§⋄✉</sup>; output o<sub>i</sub> and R<sup>&dagger;</sup>.",
    );

    expect([...container.querySelectorAll("sup")].map((node) => node.textContent)).toEqual([
      "†∗",
      "‡∗",
      "§⋄✉",
      "†",
    ]);
    expect(container.querySelector("sub")?.textContent).toBe("i");
    expect(container.textContent).not.toContain("<sup>");
    expect(container.textContent).not.toContain("<sub>");
  });

  it("在上标下标中正确渲染公式", () => {
    const container = document.createElement("div");
    container.innerHTML = renderRich("o<sub>i</sub>, $o_i$, and x<sup>$2$</sup>.");

    expect(container.querySelector("sub")?.textContent).toBe("i");
    expect(container.querySelectorAll(".katex")).toHaveLength(2);
    expect(container.querySelector("sup .katex")).not.toBeNull();
    expect(container.querySelector(".katex-error")).toBeNull();
  });

  it("含属性、错配及无关 HTML 保留为文本", () => {
    const container = document.createElement("div");
    const source =
      '<sup onclick="alert(1)">†</sup> <sub style="color:red">i</sub> ' +
      '<sup>x</sub> <sup>unclosed <img src="x" onerror="alert(2)"> ' +
      '<script>alert(3)</script> <sup><img src="x"></sup>';
    container.innerHTML = renderRich(source);

    expect(container.querySelector("sup, sub, img, script, [onclick], [style]")).toBeNull();
    expect(container.textContent?.trim()).toBe(source);
  });

  it("行内代码、代码块及转义文本保留字面标签", () => {
    const container = document.createElement("div");
    container.innerHTML = renderRich(
      "`<sup>†∗</sup>` and `<sub>i</sub>`\n\n" +
        "```html\n<sup>†∗</sup>\no<sub>i</sub>\n```\n\n" +
        String.raw`\<sup>†</sup> and &lt;sub&gt;i&lt;/sub&gt;` +
        "\n\n<sup>`</sup>`",
    );

    expect(container.querySelector("sup, sub")).toBeNull();
    expect([...container.querySelectorAll("code")].map((node) => node.textContent)).toEqual([
      "<sup>†∗</sup>",
      "<sub>i</sub>",
      "<sup>†∗</sup>\no<sub>i</sub>\n",
      "</sup>",
    ]);
    expect(container.textContent).toContain("<sup>†</sup> and <sub>i</sub>");
  });

  it("渲染独立公式", () => {
    expect(renderEquation(String.raw`E=mc^2\tag{1}`)).toContain("katex-display");
  });

  it("归一化 RouterNet 行内公式中的旧粗斜体命令", () => {
    const output = renderRich(
      String.raw`Each segment is a sub-path $S^{o} \xrightarrow[U]{\textbf { \em F }} S \xrightarrow[R]{\textbf { \em F }_{\mathrm{next}}} S^{o}_{\mathrm{next}}$.`,
    );
    expect(output).toContain("boldsymbol");
    expect(output).not.toContain(String.raw`\em`);
    expect(output).not.toContain("katex-error");
    expect(output).not.toContain("color:#cc0000");
  });

  it("归一化独立及嵌套公式中的旧强调命令", () => {
    const display = renderEquation(String.raw`{\em F}_{\mathrm{next}}`);
    const nested = renderRich(String.raw`Nested: $\textbf{\em A_{\textbf{\em B}}}$.`);
    expect(display).toContain("mathit");
    expect(display).not.toContain(String.raw`\em`);
    expect(display).not.toContain("katex-error");
    expect(nested.match(/boldsymbol/g)?.length).toBeGreaterThanOrEqual(2);
    expect(nested).not.toContain(String.raw`\em`);
    expect(nested).not.toContain("katex-error");
  });

  it("保留以 em 开头的其他命令", () => {
    const output = renderRich(String.raw`Commands: $ {\emph{word}}$ and $ {\emptyset}$.`);
    expect(output).toContain("textit");
    expect(output).toContain("∅");
    expect(output).not.toContain("katex-error");
  });

  it("格式错误由 KaTeX 显示错误内容", () => {
    const output = renderRich(String.raw`Broken: $\textbf{\em F$.`);
    expect(output).toContain("katex-error");
  });

  it("清洗后的表格文本节点仍可渲染公式", () => {
    const output = renderRich(
      String.raw`<table><tr><th>Plain</th><th>$OR_{20}$ ↓</th><th>\(OR_{40}\)</th><th>$\textbf{\em F}$</th></tr></table>`,
      true,
    );
    const container = document.createElement("div");
    container.innerHTML = output;

    expect(container.querySelectorAll("table .katex")).toHaveLength(3);
    expect(container.textContent).toContain("Plain");
    expect(container.textContent).toContain("↓");
    expect(container.textContent).not.toContain("$OR_{20}$");
    expect(output).not.toContain(String.raw`\em`);
    expect(output).not.toContain("katex-error");
  });

  it("添加公式时保留表格标签白名单", () => {
    const output = renderRich(
      '<table onclick="alert(1)"><tr><td rowspan="2" colspan="3" onmouseover="alert(2)">$x^2$<script>alert(3)</script><img src="x" onerror="alert(4)"></td><td><a href="https://example.com">link</a></td></tr></table>',
      true,
    );
    const container = document.createElement("div");
    container.innerHTML = output;
    const cell = container.querySelector("td");

    expect(container.querySelectorAll("table .katex")).toHaveLength(1);
    expect(cell?.getAttribute("rowspan")).toBe("2");
    expect(cell?.getAttribute("colspan")).toBe("3");
    expect(container.querySelector("script, img, a")).toBeNull();
    expect(output).not.toContain("onclick");
    expect(output).not.toContain("onmouseover");
    expect(output).not.toContain("onerror");
  });
});
