# Agent 五阶段改造与排障记录

2026-12-15 · edu_rag · 后端镜像 375b79841056

## 如果学生再次遇到自动转接

管理员进入管理工作台，找到「Agent 执行记录」，点击对应时间的答疑编号。记录按任务结束时间排列，时间显示为 UTC。查看最后一个失败的节点和它前面的模型请求。节点显示执行完成只说明该函数已返回，业务结果看 verdict、strategy 和最终状态。重试次数包含首次调用，同一类型的多次正常调用也会递增。

| 现象 | 判断和处理 |
| --- | --- |
| AgentDecision 失败 | 检查分类输出格式或 HTTP 错误码，尚未进入教材检索 |
| retrieve 返回空数组 | 核对学科、版本及发布状态。检索异常另走服务故障分支 |
| assess_evidence 显示 insufficient_evidence | 资料相关但不完整，检查二次检索和最终策略 |
| conflicting_evidence | 资料有关键矛盾，教师确认后再处理教材 |
| verify_general 连续拒绝 | 草稿不会发给学生，转接原因是 answer_verification_failed |
| provider_unavailable | 查模型请求中的 http_503、ProviderTimeout 或 InvalidProviderResponse。历史请求没有补录节点 |

## 1. 分类和资料依赖

修改 prototype/api/app/agents/state.py，新增 agents/policy.py、agents/prompts.py，调整 providers/llm_model.py、providers/mock_model.py。意图、题型、资料依赖和缺少条件分开校验。subject 字段供分类使用，实际检索始终使用服务端授权范围。保留 general 兼容旧适配器。模拟模型保持教材限定。

题型包括定义、解释、公式、计算、方程、证明、翻译、语法、比较、指定教材、文档、校务、缺条件、人工和未知。依赖值为 independent、preferred、required、unknown。明确的定义句式、短英文翻译可直接构造课程意图，仍需检索和审核。其余题型综合模型标签和句式。两项比较对象都给出且未报告缺失条件时，可纠正错误的澄清分类。

指定资料、校务和个人信息限制优先。指代追问和连续澄清检查最近两条学生历史。普通概念即使 general 为假仍可尝试通用复核。证明题要求明确可独立求解。模型明确无法处理、服务失败和证据冲突仍转教师。关键词规则存在误判可能。

## 2. 状态图和答案复核

修改 agents/graph.py、nodes.py、tools.py，新增 agents/verifier.py。新增 classify_policy、rewrite_query 和 decide_strategy 节点。图中简化了问候、超时和取消分支。

```mermaid
flowchart TD
 A[理解问题] --> B{应用层分类}
 B -->|缺条件| C[追问 最多两轮]
 B -->|要求人工或明确校务| H[转教师]
 B -->|学科题| R[按权限查教材]
 R --> E{证据审核}
 E -->|不足且可重查| W[改写检索词并合并结果]
 W --> R
 E -->|冲突| H
 E -->|充分| T[生成教材答案并核验引用]
 T -->|通过| P[发布]
 T -->|失败| H
 E -->|不足且已重查| S{决定策略}
 S -->|指定资料| H
 S -->|无法判断| C
 S -->|可独立求解| G[通用草稿]
 G --> V{另一次请求复核}
 V -->|通过| P
 V -->|首次失败 携带意见| G
 V -->|仍失败| H
 C -->|超过上限| H
```

通用审核要求 passed、correct、complete、relevant 同时成立，无虚构来源、无越权承诺、错误列表为空。纠正时附上具体意见。教材分支沿用引用集合、正文支持及发布版本校验。通用答案不附教材来源。审核模型可以和生成模型相同，仍可能遗漏错误。没有加入混合引用或 SymPy。

## 3. 故障处理与日志

新增 services/model_retry.py、services/agent_trace.py，调整 workers/runner.py、schema.sql 和 .env.example。原有 Redis 调度和任务租约继续生效。一次 Worker 执行内，聊天分类、证据判断、生成与审核共享最多两次额外请求。连接异常、超时、429、408、500、502、503、504 可重试。结构错误每次调用至多补一次，401 和 403 不重试。退避等待受总截止时间约束。向量服务和 Redis 重新投递不计入这个内存计数器，进程重启后计数重新开始。

| 环境变量 | 默认值 | 生效范围 |
| --- | --- | --- |
| MODEL_MAX_RETRIES | 2 | 聊天请求额外尝试次数，上限 2 |
| MODEL_RETRY_BASE_SECONDS | 1 | 退避基础秒数 |
| AGENT_GENERAL_ANSWER_ENABLED | true | 开启通用答疑 |
| AGENT_MAX_CORRECTION_ATTEMPTS | 1 | 允许 0 或 1 次纠正 |
| AGENT_TRACE_ENABLED | true | 保存执行记录 |
| MAX_RETRIEVAL_ATTEMPTS | 2 | 沿用已有检索配置 |
| MAX_CLARIFICATION_ROUNDS | 2 | 沿用已有澄清配置 |
| GENERATION_TIMEOUT_SECONDS | 60 | 包含排队的总时间预算 |

API 初始化新增 MySQL 表 agent_execution_logs，按答疑编号、会话编号建立索引。任务结束后批量记录步骤、次数、耗时、原因、分类、分片 ID 和结果。正文、学生问题、草稿和密钥不写入该表。日志写入超时不会撤销答复。进程突然终止可能缺记录，当前没有自动清理策略。

## 4. 文档和检索

services/textbook.py 清理 MinerU 表格标签，保留行、单元格和上下标。保留已有页码、来源区块、公式保护及默认 800 字上限和 120 字重叠预算。定义、定理、学习任务、知识点作为新切分边界。损坏的公式不能靠清洗自动恢复，需预览核对。既有文档保持原版本，上传新版并审核发布后才使用新分片。

providers/retrieval.py 和 llm_model.py 增加 irrelevant。空、部分相关、无关、充分、冲突分别对应 no_matching_knowledge、insufficient_evidence、irrelevant、pass、conflicting_evidence。改写词为空或重复时按核心词生成备用查询。两轮各取前五，按排名交替合并，以版本和分片 ID 去重，最多五条进入审核。services/domain.py 与 TeacherDesk.vue 增加无关资料的中文说明。

## 5. 管理后台和验收

main.py 注册 routes/agent_logs.py。管理员可访问 GET /api/v1/admin/agent-logs，支持 generation_id、session_id 与 before，每页 20 条。GET /api/v1/admin/agent-logs/{generation_id} 返回节点详情。web/src/pages/AdminConsole.vue 嵌入 components/AgentExecutionLogs.vue，支持查询、展开和分页。

新增 tests/test_agent_upgrade.py。运行 python -B -m unittest discover -s tests，33 项通过。npm.cmd run build 通过，有既有 Login.vue 导入提示。Docker 已更新 api、worker、dispatcher、reconciler、kb-worker。启动初次就绪检查超时，随后两次经前端代理检查均为 ready。未登录访问日志返回 401。模拟记录通过 MySQL 写入与详情读取验证，测试行已清理。

## 数学归纳法问题复盘

原请求在分类阶段发生服务错误。随后复测曾发生两次格式校验失败，早期版本还会将 general=false 直接作为转接依据。增加概念题直接分类后，原题提取为“数学归纳法 定义”，备用检索词为“数学归纳法 原理 步骤 适用条件”。

- 本地 Milvus 用原题检索数学学科，返回 5 条，其中 4 条正文含“归纳法”。
- 空检索配合硅基流动真实模型走完分类、两次检索、通用生成、复核和内存发布，输出包含基础步骤和归纳步骤。此项验证流程，未进行数学正确率评估。
- 自动审批拒绝了把已发布教材片段发送给外部模型的联测，原因是涉及可能非公开的教材内容。以上为分段验证。未完成含原教材的整链路、浏览器登录后操作及新版真实 PDF 重新入库测试。
