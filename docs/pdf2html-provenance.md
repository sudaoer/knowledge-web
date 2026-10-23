# PDF2HTML 代码来源

论文格式和校验规则固定于 [sudaoer/PDF2HTML](https://github.com/sudaoer/PDF2HTML) 的提交
`1c8c344476fc26bca4aa61ddebb56a514cff1733`。实现不导入该仓库的 Python 包，
也不依赖其解析环境、MinerU、Torch 或 CUDA。

| 本工具文件 | 来源与复用范围 |
| --- | --- |
| `knowledge_web/paper_models.py` | `src/pdf2html/models.py` 的论文元数据、来源、正文、片段模型，以及 `bundle.py` 的 bundle 模型；添加严格字段校验和明确的 JSON 类型。 |
| `knowledge_web/vendor_paper.py` | `bundle.py` 的规范 Markdown 渲染；`bundle_verify.py` 的版本、文档、翻译、产物、媒体和 Markdown 校验；`render.py` 的公式标签检查；`headings.py` 的重复前言判定；`util.py` 的规范 JSON 与文件哈希规则。移除构建、写报告和重型渲染依赖。 |
| `knowledge_web/papers.py` | Zotero 文件 URL 与 WSL 默认盘符映射参考 `src/pdf2html/zotero.py`；读取固定的 Local API，按确切附件身份获取路径，再核对 PDF 哈希。 |
| `frontend/paper/rendering.ts`、`PaperBlock.vue`、`types.ts`、`document.ts` | 原前端的公式、表格、图组和中英文片段渲染；增加独立批注区域和来源标识。原 MIT 许可保存在同目录 `LICENSE.pdf2html`。 |

`PaperStore` 在上述规则之外检查路径和符号链接、片段原文哈希与字段对应关系，以及读取期间的文件版本一致性。
仅返回经过完整校验的版本；构建尚未完成时进行短暂重试，仍不一致则返回可重试的 `503`。
成功校验的快照按文件身份、大小、修改时间和变更时间缓存；任一登记文件或媒体列表变化都会重新校验。

源项目采用 MIT 许可，原始版权和许可全文保留如下。该许可只涵盖代码，不授予论文、译文和图片的权利。

```text
MIT License

Copyright (c) 2026 sudaoer

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
