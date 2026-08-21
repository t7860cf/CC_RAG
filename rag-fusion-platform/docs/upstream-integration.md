# 上游集成与迁移策略

## 上游项目

| 项目 | 路径 | 短期用途 | 长期状态 |
|---|---|---|---|
| LightRAG | `..\upstream\LightRAG` | 索引、查询、图谱、WebUI 参考 | 不作为运行时必需依赖 |
| RAG-Anything | `..\upstream\RAG-Anything` | 多模态解析、content_list、modal processors | 不作为运行时必需依赖 |

## 迁移分类

每个上游能力都归入三类之一:

| 分类 | 含义 |
|---|---|
| Adapter | 短期通过适配层调用 |
| Absorb | 中期迁入自有模块 |
| Replace | 自研替代或放弃 |

## LightRAG 初步分类

| 能力 | 短期 | 中期 | 说明 |
|---|---|---|---|
| 文档上传 API | Adapter | Replace | 产品需要自己的文档 API |
| Pipeline 并发控制 | Adapter | Absorb | 需要吸收经验和关键实现 |
| Query modes | Adapter | Absorb | `hybrid`、`mix` 等需要自有化 |
| Graph storage/query | Adapter | Absorb | 图谱能力是核心资产 |
| WebUI | Reference | Replace | 可参考, 不作为最终前端 |
| Auth | Adapter | Replace | 产品需要自己的权限模型 |
| Storage backends | Adapter | Absorb | 选择性迁移 |

## RAG-Anything 初步分类

| 能力 | 短期 | 中期 | 说明 |
|---|---|---|---|
| `content_list` | Adapter | Absorb | 多模态入库核心结构 |
| ImageModalProcessor | Adapter | Absorb | 需要迁入 multimodal 模块 |
| TableModalProcessor | Adapter | Absorb | 需要迁入 multimodal 模块 |
| EquationModalProcessor | Adapter | Absorb | 需要迁入 multimodal 模块 |
| Context-aware processing | Adapter | Absorb | 影响多模态质量 |
| Parser cache | Adapter | Absorb | 需要重做为产品任务缓存 |
| QueryMixin | Adapter | Partial Absorb | 只吸收多模态查询思路 |

## 近期验证任务

1. 调用 LightRAG 完成文本索引和查询。
2. 调用 LightRAG 完成文档上传和状态追踪。
3. 调用 RAG-Anything 生成 `content_list`。
4. 验证 `content_list` 如何进入 LightRAG。
5. 验证图片、表格、公式描述能否被检索。
6. 输出兼容性矩阵。
