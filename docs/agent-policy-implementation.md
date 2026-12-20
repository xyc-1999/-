# Agent 执行记录与排查

在管理工作台打开“Agent 执行记录”，按生成任务编号查询，展开记录查看各节点和模型调用。列表使用 UTC。节点执行成功只表示函数正常返回，判断是否发布要看最终状态。执行记录在任务结束后写入，排队超时可能没有节点明细。

## 转接与失败分开看

“全部生成任务的转接和失败原因”按 generations 的状态和原因汇总全部历史，查询单个编号不改变汇总范围。直接点页面按钮创建的教师任务不经过 AI 生成流程，不计入这项统计。历史服务异常转接仍按原记录统计。

| 观察到的结果 | 如何排查 |
| --- | --- |
| student_requested、school_information | 检查学生是否明确要求真人，或询问需要学校确认的信息 |
| clarification_exhausted | 查看之前的追问及学生补充内容，检查指定教材是否已发布 |
| conflicting_evidence | 按命中片段和版本检查冲突 |
| answer_verification_failed | 对照 review_action、草稿次数和引用核验，未通过的草稿不会发送给学生 |
| failed / provider_unavailable | 检查模型调用、格式错误、限流、向量服务和剩余时间 |
| failed / task_timeout | 检查 dispatcher、worker、reconciler、队列等待与租约 |

分类日志包含意图、题型、资料依赖、独立求解标记和建议动作。复核记录包含动作，检索记录包含分片 ID。日志不保存模型自由文本理由或草稿。通过 AGENT_TRACE_ENABLED 控制节点记录。详见[提示词](agent-prompts.md)与[分流案例](agent-decision-upgrade.md)。

## 本轮改动与排查过程

1. 分类和审核曾把服务异常带入教师队列。检查图和后台任务后，将模型异常、排队超时和任务耗尽统一写为 failed，释放会话并发送 generation.failed。重试复用原问题，刷新页面后也可从历史消息取得失败任务编号。
2. 首轮真实模型样例中，导数问题分类格式不合规，判别式问题被要求补题干。增加分类字段校验诊断，扩展完整概念问法的识别，调整模拟检索对改写词的匹配。第 32 页的题目还会剔除未覆盖该页的候选。
3. 教材和通用草稿共用四种复核动作，允许按审核意见修正一次。服务重试、检索改写和草稿修正分别计数。
4. 使用真实硅基流动模型、模拟检索和内存转接验证六个固定样例。调用不会在教师队列创建任务。实际教材的召回质量需结合对应库单独核对。

## 追问和换题排查

- 举例追问曾因分类输出格式错误而失败。现在按角色传入近期已完成消息，常见举例问法直接关联上文，参见[历史窗口配置](environment-configuration.md)。
- 导数问题曾在生成正文时超时。正文使用单独的读取超时，仍受总时限约束。一般解法题优先识别题型，避免误索取具体题干。
- “一道例题加以证明”未匹配举例规则，完整方程也可能被上轮澄清影响。扩展追问表达并识别独立方程。用[路由测试](../prototype/api/tests/test_routing.py)模拟空检索与复核，检查换题、残缺等式和多变量边界。
- 针对小模型在多轮追问中容易误判 `new` 并丢失上下文的问题，现已改为原生多轮 `messages` 传递历史，新增 `standalone_question` 独立问句改写（记录在执行日志的 `standalone` 字段中）与 `has_followup_cue` 防误清保护，并完善了结构化输出容错解析与单条消息首尾保留截断，详见[上下文与格式测试](../prototype/api/tests/test_context_and_format.py)。
- 针对真实日志中暴露的完整问题被误拦 `clarify`、评审节点 83% 格式重试及模板占位符复读问题，现已隔离 `Assessment`/`VerificationResult` 的评审消息、增加 `independent` 直答通用解答路径、拆分 `verify_answer` 本地拒绝原因日志、增加 `AgentDecision` 枚举降级告警与 `_PLACEHOLDER_ECHO` 占位词拦截。详见[自主路由与防幻觉优化说明](agent-routing-and-hallucination-optimization.md)。
