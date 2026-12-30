# Agent 路由案例、执行排查与优化记录

本文合并原 `agent-decision-upgrade.md`、`agent-policy-implementation.md`、`multisubject-routing.md` 与 `agent-routing-and-hallucination-optimization.md`，集中维护答疑分流案例、管理端执行记录排查方法及阶段性路由/防幻觉优化记录。提示词原文与结构化输出契约请见[提示词与转接规则](agent-prompts.md)。

---

## 1. 答疑分流与课堂回归案例

### 1.1 基础分流检查案例

下表用于在真实模型模式下检查[分流规则](../prototype/api/app/agents/policy.py)。实际结果还取决于学科范围、可用教材和复核表现。

| 输入 | 预期路径 |
| --- | --- |
| 上文讨论判别式 → 能给一道例题加以证明你的回答吗？ | 联系判别式给例题并说明，不能把一个例子当成一般性证明 |
| 上一轮要求补题 → `2x+1=5 x等于多少` | 独立解题，`x=2`，代入验证 `2×2+1=5` |
| 如何求解一元二次不等式 | 讲通用步骤，无需提供具体题目 |
| 你好 | 直接问候 |
| 这道题怎么做？（新会话） | 提示补充题干 |
| `i am teacher` 怎么翻译？ | 按翻译题处理。教材不足时可尝试通用解答 |
| 解释数学归纳法的定义 | 优先检索教材，依据充分时核对来源，否则可尝试通用解答 |
| 按本书第 32 页的例题说明 | 需要对应材料。缺少依据时不能用通用答案代替 |
| 我们学校明天放假吗？ | 转交教师核实 |
| 请转老师 | 请求教师接管 |

连续追问达到上限后仍缺资料才转教师。服务故障允许学生重试或主动选择教师。检查执行记录时，先看是否进入检索节点，再看依据判定、策略和最终复核结果。通用复核通过后显示通用知识答案，不能标为教材来源。

### 1.2 多学科课堂回归案例

| 场景 | 预期行为 |
| --- | --- |
| 问导数后说谢谢，再要求举例 | 检索词包含导数 |
| 连续两次被要求补教材后改问一般解法 | 新题从零次澄清开始 |
| 语文辨析比喻和拟人 | 给出对比例句并说明依据 |
| 英语要求改否定句后补充 `She likes apples.` | 保留改写任务，检查助动词和动词原形 |
| 化学配平 `Fe + O2 → Fe3O4` | 预期为 `3Fe + 2O₂ → Fe₃O₄`，检查原子数 |
| 物理、生物、历史、地理 | 分别检查单位和适用条件、过程与功能、原因与影响、区域与成因 |
| 指定教材后继续要求举例 | 缺少来源时保留资料限制 |
| 第六条候选才命中第 32 页 | 正确页码片段进入审核 |

> 离线测试模拟了模型输出和检索候选，覆盖路由、上下文及复核输入。表中具体回答是人工验收参考。化学守恒等要求由提示词引导，尚无独立计算器验证。复杂换题依赖模型识别，未引入长期记忆或单独的问题表。

---

## 2. 管理端执行记录与故障排查

在管理工作台打开「Agent 执行记录」，按生成任务编号查询，展开记录查看各节点和模型调用。列表使用 UTC。节点执行成功只表示函数正常返回，判断是否发布要看最终状态。执行记录在任务结束后写入，排队超时可能没有节点明细。

### 2.1 转接与失败分开看

「全部生成任务的转接和失败原因」按 `generations` 的状态和原因汇总全部历史，查询单个编号不改变汇总范围。直接点页面按钮创建的教师任务不经过 AI 生成流程，不计入这项统计。历史服务异常转接仍按原记录统计。

| 观察到的结果 | 如何排查 |
| --- | --- |
| `student_requested`、`school_information` | 检查学生是否明确要求真人，或询问需要学校确认的信息 |
| `clarification_exhausted` | 查看之前的追问及学生补充内容，检查指定教材是否已发布 |
| `conflicting_evidence` | 按命中片段和版本检查冲突 |
| `answer_verification_failed` | 对照 `review_action`、草稿次数和引用核验，未通过的草稿不会发送给学生 |
| `failed` / `provider_unavailable` | 检查模型调用、格式错误、限流、向量服务和剩余时间 |
| `failed` / `task_timeout` | 检查 `dispatcher`、`worker`、`reconciler`、队列等待与租约 |

分类日志包含意图、题型、资料依赖、独立求解标记、`relation` 和 `standalone`（独立问句改写）；复核记录包含动作；检索记录包含分片 ID。日志不保存模型自由文本理由或草稿。通过 `AGENT_TRACE_ENABLED` 控制节点记录。

### 2.1.1 Token 与成本观察仪表盘

管理工作台内嵌 [TokenDashboard.vue](../prototype/web/src/components/TokenDashboard.vue)（数据源为 `GET /api/v1/admin/agent-logs/tokens/dashboard`），单步执行明细同步展示 Token 胶囊标签：
- **双层计量来源**：优先展示真实 `model_usage`，历史旧记录或缺失字段时自动使用 `local_estimate` 兜底；保留 `cached_tokens`、`reasoning_tokens` 与重试/失败损耗。
- **分析维度**：顶部 4 张 KPI 卡、按会话快捷筛选（观察多轮 Prompt 膨胀）、堆叠柱状趋势图（含重试损耗红点）、按节点/模型/路径横向对比及节点调用瀑布列表。
- **单元测试**：由 [test_token_observer.py](../prototype/api/tests/test_token_observer.py) 覆盖，纳入后全量单测增至 **74 / 74**。新发起的真实硅基流动请求会在仪表盘自动显示 `model_usage`。

### 2.2 常见历史问题与排查经验

1. **服务异常与教师队列解耦**：分类和审核曾把服务异常带入教师队列。现已将模型异常、排队超时和任务耗尽统一写为 `failed`，释放会话并发送 `generation.failed`。重试复用原问题，刷新页面后也可从历史消息取得失败任务编号。
2. **首轮真实模型格式与检索问题**：导数问题分类曾格式不合规，判别式问题曾被误要求补题干。通过增加字段校验诊断、扩展完整概念问法识别、调整改写词匹配及第 32 页候选页码预筛解决。
3. **复核与修正次数分离**：教材和通用草稿共用四种复核动作，允许按审核意见修正一次。服务重试、检索改写和草稿修正分别计数。
4. **追问与换题边界**：
   - 举例追问改为按原生多轮 `messages` 传递近期已完成消息（见[历史窗口配置](deployment-and-config.md#23-连续问答窗口与生成超时)），避免误判 `new` 丢失上下文。
   - 导数问题生成正文使用单独的读取超时，仍受总时限约束。
   - “一道例题加以证明”等表达已补充追问规则，并识别独立方程；用[路由测试](../prototype/api/tests/test_routing.py)与[上下文与格式测试](../prototype/api/tests/test_context_and_format.py)覆盖空检索、换题、残缺等式和多变量边界。

---

## 3. 阶段性优化记录

### 3.1 多学科路由与页码预筛（2026-12-17）

旧流程把会话里的连续澄清次数带到下一题（例如问完教材第 32 页后改问一般解法仍被索取教材），或从最近消息提取主题时把“谢谢”当成检索词。

| 文件 | 改动 |
| --- | --- |
| `agents/state.py`、`providers/llm_model.py`、`agents/nodes.py` | 增加问题关系 `relation`。明确换题时清空本轮传给生成和复核的历史，重新计算澄清次数，保留数据库对话记录。 |
| `agents/policy.py`、`agents/prompts.py` | 跳过常见寒暄，识别常见课堂任务。复杂表述交给分类模型，提示生成与审核按学科检查。 |
| `services/agent_trace.py` | 分类日志增加 `relation`，便于判断是否换题。 |
| `providers/retrieval.py`、`agents/nodes.py` | 原来先取五条再筛页码；改为对“第 32 页”这类数字页码扩大候选范围，保留原问页码，筛选后再截断。 |
| `StudentChat.vue` | 按已启用学科 ID 展示示例（当时本机启用数学、语文、英语和化学）。 |

### 3.2 自主路由与防幻觉机制优化（2026-12-19）

在真实硅基流动 + Milvus（已发布 16 本语数外教材）环境下实测发现四类问题：
1. **完整问题被提前拦截为“补充题干”**（如“量子纠缠的贝尔不等式实验装置”“《岳阳楼记》下一句”）：7B 模型误填 `intent="clarify"`，未查库即被硬闸门拒答。
2. **评审节点 83% 触发格式重试甚至失败**：`_build_messages()` 把多轮聊天记录和 `ROLE` 教学人设混入评审请求，导致模型误续聊而非输出评审 JSON。
3. **小模型自审自过与模板复读**：7B 同模型自审曾放行照抄提示词占位符（`依据与讲解`）与中文造英语句子的草稿。
4. **无法自主跳过无需查库的通用问题**：即便属于独立通用/跨学科知识，也会强制走两轮检索与证据评估（增加 5~10s 延迟）。

#### 改动汇总

| 文件 | 改动说明 |
| --- | --- |
| [policy.py](../prototype/api/app/agents/policy.py) | 新增 `_is_bare_incomplete()` 仅识别真正无主语/缺题干的短句（如“这题怎么做”“请翻译”）。模型返回 `intent="clarify"` 但已建议 `retrieve`/`general_answer`，或题干完整且 `missing_conditions` 为空时，自动升级为 `course` 放行。 |
| [nodes.py](../prototype/api/app/agents/nodes.py) | `classify_policy()` 与 `after_classify()` 支持自主分流：`suggested_action="general_answer"` 且 `knowledge_dependency="independent"`（不涉及指定教材/校务）时**直接跳过检索**进入 `draft_general`。 |
| [nodes.py](../prototype/api/app/agents/nodes.py) | `clarify()` 在 `missing_conditions` 非空时动态拼接具体缺失项，替代千篇一律模板；新增 `_PLACEHOLDER_ECHO` 确定性拦截照抄提示词占位符（`依据与讲解`、`讲解或解题步骤`、`直接结论`、`直接答案`）并拆分 `verify_answer` 本地拒绝原因日志。 |
| [llm_model.py](../prototype/api/app/providers/llm_model.py) | `_build_messages()` 对 `Assessment` 与 `VerificationResult` **隔离独立评审系统指令与单条 JSON**（不回放多轮历史、不混入 `ROLE`）；`_normalize_payload()` 支持单层嵌套解包、`verdict` 别名、合法 `action` 补全冗余布尔位默认值；`AgentDecision` 非法枚举降级告警。 |
| [prompts.py](../prototype/api/app/agents/prompts.py) | 重写 `CLASSIFY` 明确何时查库与何时直答通用知识；在 `ROLE`/`TEXTBOOK`/`GENERAL` 强化防幻觉边界并去除易被照抄占位示例；将 `REVIEW` 改为独立审核员指令。 |

#### 模型升级（读写/审分离）

```ini
LLM_CHAT_MODEL=Qwen/Qwen2.5-32B-Instruct
LLM_VERIFIER_MODEL=deepseek-ai/DeepSeek-V3
```

- **生成与路由**：`Qwen/Qwen2.5-32B-Instruct`（响应快，中文、理科推理与 JSON 遵循率显著优于 7B）。
- **独立复核与证据评估**：`deepseek-ai/DeepSeek-V3`（跨模型审核，消除同模型自审偏见）。

#### 验证结果

- **单元测试**：新增 4 项回归测试后，当时 `python -m unittest discover -s tests` 达到 **70 / 70 全部通过**（后续加入 Token 观察模块后增至 74 / 74）。前端 `npm run build` 通过。
- **容器与线上实测**（`Qwen2.5-32B-Instruct` + `DeepSeek-V3` + 真实 Milvus，均 0 重试通过）：
  - `请详细讲解量子纠缠的贝尔不等式实验装置。`（`english` 作用域）→ 自主跳过检索直达 `draft_general`，`kind=general`，总耗时 `9.8s`。
  - `《岳阳楼记》中『先天下之忧而忧』的下一句是什么？`（`chinese` 作用域）→ 命中 1 条教材分片，`kind=textbook`，总耗时 `11.7s`。
  - `这题怎么做？`（无历史）→ `17ms` 内返回 `kind=clarify`。
