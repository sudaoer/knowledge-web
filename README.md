# 知识库与论文批注

在浏览器中阅读、编辑现有 Markdown 知识库，查看 PDF2HTML 中英文论文与原 PDF，并把正文批注整理进笔记。内容继续保存在原目录，论文生成文件只读，批注独立保存为 JSON。

面向 Linux／WSL 上的个人本机服务与局域网访问。界面支持电脑和平板横屏，最小验收宽度为 1024 CSS px。

## 安装和启动

```bash
pixi install
pnpm install --frozen-lockfile
pnpm build
cp knowledge-web.example.toml knowledge-web.local.toml
pixi run python -m knowledge_web set-password
pixi run serve
```

根据终端输出的地址打开浏览器。首次启动在 `49152..65535` 中随机选择可用端口，保存后继续复用。端口被占用时可使用 `pixi run serve --port <端口>`。同一配置只允许一个服务实例。

在启动终端按 `Ctrl+C` 后，服务会等待正在处理的请求完成，释放监听端口与实例锁，并显示停止提示。Python 进程以状态码 130 退出。

本工具的 Python 环境只包含阅读与编辑所需依赖；PDF2HTML 继续负责论文解析、翻译、生成及核验。

## 路径配置

编辑不受 Git 跟踪的 `knowledge-web.local.toml`。相对路径以配置文件所在目录为基准。

| 参数 | 用途 |
| --- | --- |
| `knowledge_root` | 现有知识库根目录，包含人工 Markdown 和 `library/papers/` |
| `pdf2html_root` | 可选，用于查找 `.work/jobs/` 中的原 PDF |
| `readonly_roots` | 允许读取的外部报告目录或具体文件；默认空列表 |
| `state_dir` | 端口、实例锁及访问口令的本机存储目录，默认 `.state` |

现有笔记中指向研究项目的图片、CSV、JSON 或文档，可把对应目录或文件加入 `readonly_roots`。文件实际路径必须位于知识库或允许范围内；隐藏文件、凭据路径和越界符号链接会被拒绝。

使用其他配置文件启动：

```bash
pixi run serve --config /path/to/knowledge-web.local.toml
```

## 使用流程

1. 从左侧目录打开知识条目，或从论文书架打开论文。
2. 点击编辑进入 Markdown 源码与实时预览；编辑停止 500 毫秒后自动写回文件，持续输入时最多每 2 秒提交一次。新建条目可选择知识库中的模板。
3. 在论文正文中选择文字，点击“添加批注”创建高亮，评论和颜色修改自动保存；图表和公式可对整个块批注。批注侧栏可以定位、筛选、修改和删除批注。
4. 点击加入笔记，选择目标条目或创建论文笔记。摘录和相对来源链接自动写入目标文件。
5. 通过来源链接返回论文块，或通过批注链接恢复具体选区。搜索同时覆盖知识条目、论文中英文正文和批注。

编辑器保存 Markdown 原文，不重新序列化 YAML。无实质修改时不重写文件；修改时保留 UTF-8 BOM 与原换行风格。页面显示自动保存状态；保存失败时保留当前编辑并自动重试。切换条目前会等待写入完成，失败或冲突时保留当前位置；刷新或关闭有待写入内容的页面时会显示离开提醒。

顶栏的“个性化”可选择浅色、深色、暖纸配色，或自行设置背景色、文字色和强调色。阅读字号为 12–28px（默认 17px），源码字号为 12–24px（默认 13px），调整后立即生效。知识正文、实时预览与论文 HTML 正文共用阅读字号，论文的 A−/A+ 也调整这一设置；原 PDF 继续使用自身的缩放。导航和按钮字号保持固定。

外观设置保存在当前浏览器的同一站点内，刷新后恢复，跨设备分别设置。“恢复默认”只重置外观，保留当前编辑、批注和阅读位置。

服务在文件锁内核对版本再原子写入。页面可见时每 1.5 秒检查本地文件变化，重新聚焦立即检查。目录、正文、论文与批注发生变化时自动更新，保留阅读位置。存在网页待写入修改时暂停自动保存，保留当前编辑并要求合并；确认合并后继续自动保存。文件被外部删除时停止写入并提示。该锁仅协调本服务内的写入，外部编辑器仍使用自身的文件操作机制。

旧版文档和批注的浏览器草稿会被清除，文件内容以磁盘为准；外观与阅读位置继续保存在浏览器中。

## 论文与批注

支持 PDF2HTML `PaperBundle schema_version=1`、`Document schema_version=2`。书架只展示通过完整校验的 bundle，生成过程中的临时不一致会重试并显示状态。

正文批注存入 `annotations/<UUID>.json`；它们绑定来源附件、PDF 哈希、bundle 版本、语言和具体文字。重新生成后，仅在内容及上下文能唯一确定位置时恢复。来源更换、文字删除或位置有歧义时，原摘录仍保留，批注进入待重新定位状态。

中文和英文文字分别定位；切换语言不会把英文选区直接投射成中文文字范围。元数据摘要、正文、图注和注释分别建立锚点，公式按原子内容处理。

原 PDF 按以下顺序取得：配置的 PDF2HTML 工作目录 → Zotero Local API 对应附件。均核对源 SHA-256 后通过本服务提供。Zotero 需在服务端所在机器运行，允许其他应用访问本地 API；WSL 会处理 Windows 文件地址映射。原 PDF 缺失或不匹配时，正文阅读与批注仍可使用。

## 局域网

`pixi run serve` 默认启用局域网监听。首次使用时，先交互式设置至少 12 个字符的访问口令：

```bash
pixi run python -m knowledge_web set-password
pixi run serve
```

在其他设备中使用服务端局域网 IP 和终端显示的端口。口令通过隐藏输入设置，本机只存加盐哈希；登录会话有效期为一天，重启服务后需要重新登录。仅需本机访问时，使用 `pixi run python -m knowledge_web serve`，只监听 `127.0.0.1`。

局域网模式也允许 Tailscale 使用的 `100.64.0.0/10` 共享地址段，以及 ZeroTier 等虚拟组网使用的私有地址段。通过服务端对应的虚拟内网 IP 和相同端口访问，仍需输入个人口令。

## 检查与备份

```bash
pixi run typecheck
pixi run test
pnpm typecheck
pnpm test
pnpm build
pixi run install-browser
pixi run test-browser
```

测试中的写入使用临时知识库。备份现有知识库时，一并备份新增 `annotations/`；它与 Markdown 文件共同构成需要保留的内容。搜索索引可重建，本机状态目录不属于知识文件。源 PDF 继续由原来的 Zotero／PDF2HTML 工作目录管理。

接口和数据格式见 [接口约定](docs/contracts.md)，PDF2HTML 复用代码和许可证见 [来源说明](docs/pdf2html-provenance.md)，本版检查结果见 [验收记录](docs/validation.md)。

构建时从锁定的生产依赖收集许可，连同 PDF2HTML 和 KaTeX 字体许可一起放入应用的 `licenses/`。更新前端依赖后，`pnpm build` 会重新生成依赖许可汇总。
