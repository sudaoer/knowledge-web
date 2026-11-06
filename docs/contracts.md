# 模块与接口约定

所有 API 错误返回 `{"detail":"中文说明"}`。版本号使用 SHA-256 字符串（不含引号）；HTTP ETag 带引号。更新和删除必须提交 If-Match。页面按查询参数导航：`/?doc=<path>`、`/?paper=<id>&lang=zh-CN|en|bilingual&annotation=<uuid>#block-b0001`。

## 文档与资源

- `GET /api/workspace` → `{workspace_id,name,documents:[{path,title,readonly}],templates:[{path,title,readonly}]}`。
- `GET /api/documents?path=...` → `{path,content,revision,readonly,metadata}`。
- `POST /api/documents` 请求 `{path,content}` 创建，已有文件返回 409。
- `PUT /api/documents?path=...` 请求 `{content}`，响应更新后文档；缺 If-Match 为 428，冲突为 412。
- `GET /api/backlinks?path=...` → `[{path,title,readonly}]`。
- `GET /api/resolve?from=...&href=...` → `{kind,path?,paper_id?,language?,anchor?,href?,message?}`，kind 为 document/paper/annotation/resource/external/missing/denied/directory。
- `GET /api/resources?from=...&path=...` 提供授权文件；目录返回 `{kind:"directory",entries:[{name,path,is_dir}]}`。

## 论文

- `GET /api/papers` → `{papers:[{paper_id,title,title_zh,creators,date,doi,tags,bundle_revision}],errors:[{paper_id,message}]}`。
- `GET /api/papers/{paper_id}` 返回完整原 bundle。
- `GET /papers/{paper_id}/{asset_path}` 仅允许经 bundle 验证登记的媒体/Markdown。
- `GET /api/papers/{paper_id}/pdf-status` → `{available,reason?,sha256?}`。
- `GET /api/papers/{paper_id}/pdf` 提供已验证 PDF 的 Range 响应。

`DocumentBlock.kind="algorithm"` 使用 `source` 保存带换行和缩进的伪代码，并通过
`segment_id` 关联中文译文。阅读器逐行渲染数学公式，保留原始编号；每种语言各自使用
一个文字批注区域，也支持整块批注。Markdown 产物使用引用块、硬换行及 `&nbsp;`
保留算法步骤和缩进。`code` 继续显示字面文本。

## 批注

`Annotation` 为 `{schema_version:1,id,paper_id,bundle_revision,source:{library_prefix,item_key,attachment_key,sha256},targets:[Target],body,color,created_at,updated_at}`。`color` 为 yellow/green/blue/pink。`Target` 为 `{kind:"text"|"block",block_id,field:"source"|"caption"|"footnote"|"meta.title"|"meta.abstract"|"note",language:"en"|"zh-CN",content_hash,exact,prefix,suffix,start,end}`。范围按 Unicode 码点，文本投影算法版本 `selector_version:1` 放在每个 Target 上。元数据 block_id 使用 meta.title/meta.abstract，注释使用其原 note id。整块目标也携带内容哈希和可读摘录。

- `GET /api/annotations?paper_id=...` → `[{annotation,revision}]`，不带 paper_id 返回全部；按来源身份关联标题更名后的论文。
- `GET /api/annotations/{id}` → `{annotation,revision,current_paper_id}`，最后一项为当前来源所对应的论文入口，供标题更名后的导航使用。
- `POST /api/annotations` 请求完整 Annotation，id 与日期由前端产生；创建冲突 409。
- `PUT /api/annotations/{id}` 请求完整 Annotation，带 If-Match。
- `DELETE /api/annotations/{id}` 带 If-Match，响应 204。
- 新建及更改锚点时核对 bundle_revision；仅编辑评论/颜色允许保留失效目标。失效目标的解析与重新绑定由前端执行；后端校验结构、来源和版本。

## 搜索与会话

- `GET /api/search?q=...` → `[{kind:"document"|"paper"|"annotation",title,excerpt,path?,paper_id?,block_id?,annotation_id?}]`。
- `POST /api/session` 请求 `{password}`；局域网会话使用 HttpOnly Cookie。本机默认无需登录。

## 组件边界

`DocumentStore` 管理文档原文、文件版本和授权资源，`PaperStore` 提供经验证的论文快照与 PDF，`AnnotationStore` 保存独立批注文件。SQLite 搜索数据完全由这些内容重建。

论文组件向主应用发出 `insertNote(markdown,paperId)`，其中链接以知识库根为基准；主应用在用户选择目标笔记后转换为该文件的相对路径并自动写入文件。

文档及批注编辑使用现有写入接口自动保存，继续通过 `If-Match` 校验版本。`PaperReader` 暴露 `flushPendingEdits(): Promise<boolean>` 和 `hasPendingEdits`，供主应用在导航前等待写入、在离开页面前检查未完成修改。前端每 1.5 秒轮询已有读取接口，仅版本变化时更新界面；页面隐藏时暂停轮询，聚焦后立即同步。
