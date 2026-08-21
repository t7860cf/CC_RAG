# 2026-07-01 入库状态与用量监控遗留问题

本文件只记录本次排查发现、但未在本次修复范围内处理的产品逻辑问题。

## OPEN-A LightRAG 后台失败状态未同步到产品任务状态

状态：待处理

事实来源：
- 中文文件名入库测试中，LightRAG `/documents/track_status/upload_20260701_225257_11df8df8` 已返回 `failed`。
- 失败阶段为 `parse`，错误为 `MinerU local task submission for '_AI.pdf' failed: HTTP 502 empty response body`。
- 产品库 `tasks` 仍保持 `running / index_processing`，文档状态仍为 `indexing`。

当前判断：
- 这是产品状态同步问题，不是本次文件名功能修复范围。
- 产品层需要在轮询或列表刷新时识别 LightRAG `failed/error`，并同步到任务、文档和前端状态。

影响：
- 用户会看到“入库处理中”，但后台实际已经失败。
- 容易误判为入库很慢，无法及时看到失败原因。

后续处理：
- 在产品侧任务同步逻辑中增加 LightRAG failed/error 分支。
- 前端状态展示区显示失败阶段、失败原因和可重试提示。

## OPEN-B 用量监控缺少入库流程事件解释

状态：待处理

事实来源：
- 本次失败发生在 LightRAG parse 阶段，未进入 LLM、embedding 或 rerank。
- 产品用量表只有 `confirm_index` 提交记录，token 为 0。
- 前端用量监控看不到模型调用，用户无法区分“没有调用模型”和“用量记录缺失”。

当前判断：
- 这是产品用量审计口径问题，不是本次文件名功能修复范围。
- 用量监控需要补充流程事件或任务事件，说明当前入库卡在/失败在哪个阶段，以及是否已经发生模型调用。

影响：
- 当任务在 parse 阶段失败时，用量监控为空容易造成误解。
- 不利于排查异常扣费、缓存未命中和后台持续调用问题。

后续处理：
- 用量监控区区分“模型调用明细”和“流程事件”。
- 入库任务至少记录 submit、parse、index、embedding/LLM 起点、失败阶段。
- 对 token 为 0 的提交事件，展示“尚未进入模型调用阶段”而不是空状态。
