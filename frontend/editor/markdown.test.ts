import { describe, expect, it } from 'vitest';
import { renderDocument, withoutFrontmatter } from './markdown';

describe('Markdown 阅读视图', () => {
  it('隐藏中文 YAML 并生成可跳转且不重复的标题', () => {
    const input = '---\r\n标题: 原始标题\r\n状态: 草稿\r\n---\r\n# 中文标题\n## 方法\n## 方法\n';
    const result = renderDocument(input, 'notes/a.md');
    expect(result.html).not.toContain('状态:');
    expect(result.headings).toEqual([{ id: '中文标题', level: 1, title: '中文标题' }, { id: '方法', level: 2, title: '方法' }, { id: '方法-1', level: 2, title: '方法' }]);
    expect(result.html).toContain('id="方法-1"');
    expect(input).toContain('\r\n');
    expect(withoutFrontmatter('无 YAML\n---\n正文')).toBe('无 YAML\n---\n正文');
  });
  it('相对图片经授权资源接口读取，普通链接保留原始目标', () => {
    const result = renderDocument('![图](../../evidence/chart.png)\n\n[论文](../paper.md#block-b0001)\n\n<img src="figure.png" onerror="alert(1)">', 'notes/papers/a.md');
    const container = document.createElement('div');
    container.innerHTML = result.html;
    const image = container.querySelector('img')!;
    expect(image.getAttribute('src')).toBe('/api/resources?from=notes%2Fpapers%2Fa.md&path=..%2F..%2Fevidence%2Fchart.png');
    expect(container.querySelector('a')!.getAttribute('href')).toBe('../paper.md#block-b0001');
    expect(result.html).not.toContain('onerror');
    expect(container.querySelectorAll('img')[1]!.getAttribute('src')).toContain('path=figure.png');
  });
  it('清理脚本和不可信样式，公式保留布局所需样式及表格', () => {
    const result = renderDocument('<script>alert(1)</script>\n\n<div style="position:fixed;inset:0">正文</div>\n\n$x^2$\n\n$$\n\\frac{a}{b}\n$$\n\n| a | b |\n|---|---|\n| 1 | 2 |', 'a.md');
    expect(result.html).not.toContain('<script');
    expect(result.html).not.toContain('position:fixed');
    expect(result.html).toContain('class="katex"');
    expect(result.html).toContain('style=');
    expect(result.html).toContain('math-display');
    expect(result.html).toContain('<table>');
  });
  it('保留行内 HTML 的链接和上下标嵌套', () => {
    const result = renderDocument('见 <a href="../evidence.md">证据</a>，H<sub>2</sub>O，<span style="position:fixed">普通正文</span>。', 'notes/a.md');
    expect(result.html).toContain('<a href="../evidence.md">证据</a>');
    expect(result.html).toContain('H<sub>2</sub>O');
    expect(result.html).toContain('<span>普通正文</span>');
  });
});
