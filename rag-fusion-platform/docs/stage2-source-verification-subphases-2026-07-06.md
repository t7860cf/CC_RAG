# 阶段二：来源核验与资产展示子阶段计划

记录日期：2026-07-06

本文用于拆分阶段二实施范围，避免把来源核验、资产展示、DOCX、检索质量和用量审计混在一起。

当前阶段判断入口：

```text
docs/current-progress-2026-07-06.md
```

当前阶段二目标：

```text
把来源展示从“产品层包装引用”改为基于 LightRAG final chunk 和 sidecar provenance 的可核验来源链。
```

阶段二固定链路：

```text
answer citation
  -> LightRAG reference / final chunk
  -> final_chunk.sidecar.refs
  -> blocks.jsonl / product source_blocks
  -> source text / table / drawing / image / equation asset
  -> 原文页 / 上下文 / 资产区域
```

## 2-A：来源链路事实源打通

目标：先把后端来源事实链打稳，不做复杂 UI。

范围：

- 从答案 citation 或 final chunk id 定位 LightRAG final chunk。
- 从 final chunk 读取 LightRAG `sidecar.refs`。
- 把 LightRAG source refs 映射到产品 `source_blocks`。
- 返回 source block 的 page/bbox/context。
- 对 table/drawing/image/equation 只做类型标记和资产占位，不做复杂渲染。

需要预留给 2-C 的字段：

- `source_type`: `text | table | image | drawing | equation | mixed`
- `display_mode`: `text | asset | mixed`
- `asset_ids`
- `assets`
- `positions`
- `page_idx`
- `bbox`
- `raw_placeholder_types`

不做：

- 不渲染表格。
- 不展示图片区域。
- 不做 OCR/VLM。
- 不重写 chunk。
- 不伪造 citation。

验收标准：

- 每个可展示 citation 能定位到 final chunk。
- 每个 final chunk 能返回至少一个 source block，或明确返回不可核验状态。
- API 返回答案句、final chunk、source blocks、上下文、page/bbox 和 asset 占位字段。
- 不向用户返回 `source mapping missing` 这类调试文案。

## 2-B：文本来源核验 UI

目标：把文本类来源核验做成用户可用闭环。

范围：

- 来源核验弹窗或抽屉。
- 展示答案中哪句话用了该证据。
- 展示命中的 final chunk。
- 展示 chunk 在原文上下文中的位置。
- 支持页码定位和 block 级高亮。

不做：

- 不做完整表格渲染。
- 不做图片缩略图和原文区域裁剪。
- 不做检索质量调优。

验收标准：

- 点击答案引用能打开来源核验。
- 用户能看到答案句、证据 chunk 和原文上下文。
- 页面不显示 raw_json、bbox、内部 source id。
- 文本 PDF 的来源核验可以闭环。

## 2-C：表格 / 图片 / drawing / equation 资产展示

目标：解决 raw `<table>` / `<drawing>` 裸露问题。

范围：

- 从 LightRAG sidecar `tables.json` / `drawings.json` / `equations.json` 和产品 `document_assets` 读取资产。
- table 渲染为结构化表格或可读摘要。
- drawing/image 展示为资产卡片、缩略图、caption、OCR/VLM 描述或原文页区域。
- equation 展示为 latex/text/image。
- chunk 文本中的 raw placeholder 在 UI 层替换为资产组件或可读标记。

不做：

- 不把 placeholder 简单删除。
- 不在产品层重新解析 PDF。
- 不把资产展示混成调试面板。

验收标准：

- 用户不再看到 `<table>` / `<drawing>` 裸标签。
- 表格能以可读形式打开。
- 图片/drawing 能作为资产或原文区域打开。
- 来源核验能关联到对应资产。

## 2-D：DOCX 环境与链路验证

目标：补齐 Office 文档作为环境部署项，不干扰 PDF 主链路。

范围：

- 安装或配置 LibreOffice。
- 检测 `soffice` 是否可用。
- 缺失时展示明确失败原因。
- 用 DOCX 样本跑上传、解析、入库、final chunk、来源核验。

不做：

- 不把 DOCX 失败拉回阶段一阻塞。
- 不因为 DOCX 环境问题改 PDF 主链路。

验收标准：

- 缺 LibreOffice 时错误清楚。
- 配置 LibreOffice 后 DOCX 能跑完整链路，或明确归因到上游解析限制。
- DOCX 的 chunk 和来源映射不污染 PDF 链路。

## 推荐执行顺序

```text
2-A 来源链路事实源
  -> 2-B 文本来源核验 UI
  -> 2-C 表格 / 图片 / drawing / equation 资产展示
  -> 2-D DOCX 环境与链路验证
```

2-A 必须为 2-C 预留资产字段，但不实现资产复杂展示。

2-D 可并行准备环境，但验收放在 PDF 来源核验链路稳定之后。
