# 答疑自主路由与防幻觉机制优化说明

2026-12-19 · [提示词与转接规则](agent-prompts.md) · [执行记录与排查](agent-policy-implementation.md) · [运行配置](environment-configuration.md)

## 1. 背景与线上日志诊断

在真实硅基流动 + Milvus（已发布 16 本语数外教材）环境下实测发现，系统存在四类核心体验与稳定性问题：

1. **完整问题被提前拦截为“补充题干”**：如提问“请详细讲解量子纠缠的贝尔不等式实验装置”或“《岳阳楼记》中『先天下之忧而忧』的下一句是什么？”，模型在分类节点返回 `intent="clarify"`（甚至同时写了 `suggested_action="retrieve"`），服务端未查知识库就直接进入 `clarify` 节点返回硬编码模板。
2. **评审节点 83% 触发格式重试甚至失败**：`VerificationResult` 的 8 个必填字段在 `Qwen/Qwen2.5-7B-Instruct` 上频繁出现全字段 `missing`。根因在于 `_build_messages()` 把多轮聊天记录和教学助手人设（`ROLE`）也传给了评审节点，导致模型误以为要继续回答学生问题而非输出评审 JSON。
3. **小模型自审自过与模板复读**：7B 模型既做生成又做复核，曾出现直接照抄提示词占位符（`依据与讲解`）、英语造句输出中文但仍自审 `PASS` 的情况。
4. **模型无法自主跳过无需查库的通用问题**：即便模型判断问题属于独立通用/跨学科知识，也会强制经历两轮检索与证据评估，增加 5~10 秒无效延迟。

---

## 2. 本次优化改动汇总

### 2.1 模型自主决策是否查库 & 消除误拦 `clarify`

| 文件 | 改动说明 |
| --- | --- |
| [policy.py](../prototype/api/app/agents/policy.py) | 新增 `_is_bare_incomplete()` 仅识别真正无主语/缺题干的短句（如“这题怎么做”“请翻译”）。当模型返回 `intent="clarify"` 但已建议 `retrieve`/`general_answer`，或题干完整且 `missing_conditions` 为空时，自动升级为 `course` 放行，不再提前拒答。 |
| [nodes.py](../prototype/api/app/agents/nodes.py) | 在 `classify_policy()` 与 `after_classify()` 中增加自主分流：当模型明确判定 `suggested_action="general_answer"` 且 `knowledge_dependency="independent"`，同时不涉及指定教材/校务私有信息时，允许**直接跳过检索**进入 `draft_general`；涉及课内知识点或指定教材时仍走知识库检索与证据校验。 |
| [nodes.py](../prototype/api/app/agents/nodes.py) | 改进 `clarify()` 文案生成：当 `missing_conditions` 非空时，动态拼接具体缺失项（如“为了准确解答，请补充以下信息：圆的半径、圆心角。”），替代千篇一律的通用模板。 |

### 2.2 评审节点隔离、容错归一化与防幻觉加固

| 文件 | 改动说明 |
| --- | --- |
| [llm_model.py](../prototype/api/app/providers/llm_model.py) | `_build_messages()` 区分对话节点与评审节点：对 `Assessment` 与 `VerificationResult` 仅传独立评审系统指令和单条 JSON 数据，**不再回放多轮聊天角色、不再混入 `ROLE` 助手人设**，从根源避免评审模型误续聊。 |
| [llm_model.py](../prototype/api/app/providers/llm_model.py) | `_normalize_payload()` 增强 `VerificationResult` 容错：自动解包单层嵌套对象（如 `{"review": {...}}`）、兼容 `verdict` 别名；当 `action` 合法（`PASS`/`REVISE`/`CLARIFY`/`HANDOFF`）时自动补全被省略的冗余布尔位默认值，同时保留缺少 `action` 时的报错底线。 |
| [nodes.py](../prototype/api/app/agents/nodes.py) | 新增 `_PLACEHOLDER_ECHO` 确定性本地拦截规则，在 `verify_answer` 与 `verify_general` 阶段直接拒绝照抄提示词占位符（`依据与讲解`、`讲解或解题步骤`、`直接结论`、`直接答案`）的草稿并触发修正。 |
| [prompts.py](../prototype/api/app/agents/prompts.py) | 重写 `CLASSIFY` 明确模型自主判断何时查库（`required`/`preferred`）与何时直答通用知识（`independent` + `general_answer`）；在 `ROLE`/`TEXTBOOK`/`GENERAL` 中强化防幻觉边界（宁可诚实说明不确定细节，严禁编造公式、页码、书名、人物或实验参数），并去除易被模型照抄的占位示例文案；将 `REVIEW` 改为独立评审员指令。 |

### 2.3 模型配置升级（读写/审分离）

在本地 `.env` 中将模型配置从单一 7B 模型升级为跨模型独立复核组合（均已通过硅基流动接口连通性验证）：

```ini
LLM_CHAT_MODEL=Qwen/Qwen2.5-32B-Instruct
LLM_VERIFIER_MODEL=deepseek-ai/DeepSeek-V3
```

- **生成与路由**：`Qwen/Qwen2.5-32B-Instruct`（响应快，中文与理科推理、JSON 遵循率显著优于 7B）。
- **独立复核与证据评估**：`deepseek-ai/DeepSeek-V3`（跨模型审核，消除同模型自审偏见，显著降低幻觉漏放）。

---

## 3. 测试与验证

- **单元测试**：在 [test_context_and_format.py](../prototype/api/tests/test_context_and_format.py) 中新增 4 项专项回归测试，覆盖：
  - 完整问题被误判 `clarify` 时放行检索与通用解答；
  - `independent` + `general_answer` 自主跳过检索直达通用解答；
  - `Assessment`/`VerificationResult` 评审消息隔离及嵌套/精简审核 JSON 解析；
  - 带具体 `missing_conditions` 时的动态追问文案。
- 在 `prototype/api` 执行 `python -m unittest discover -s tests`：**70 / 70 全部通过**。
- **容器与线上验证**（`Qwen/Qwen2.5-32B-Instruct` + `deepseek-ai/DeepSeek-V3` + 真实 Milvus 知识库，均 0 重试一次通过）：
  - `请详细讲解量子纠缠的贝尔不等式实验装置。`（`english` 作用域）：模型自主判定为独立通用知识，跳过检索直达 `draft_general` 并通过 DeepSeek-V3 复核，返回 `kind=general`，总耗时 `9.8s`（此前被误拦 `clarify` 或复核崩溃）。
  - `《岳阳楼记》中『先天下之忧而忧』的下一句是什么？`（`chinese` 作用域）：模型自主触发知识库检索并命中 1 条教材分片，准确回答“后天下之乐而乐”并通过复核，返回 `kind=textbook`，总耗时 `11.7s`（此前被误拦 `clarify`）。
  - `这题怎么做？`（无历史）：17ms 内正确返回 `kind=clarify`，保留对真实残缺题干的拦截边界。
