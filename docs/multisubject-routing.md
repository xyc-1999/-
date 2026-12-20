# 多学科答疑改动与验证

2026-12-17 · [技术设计](intelligent-qa-technical-design.md) · [提示词](agent-prompts.md)

## 为什么会误转教师

旧流程把会话里的连续澄清次数带到下一题。学生问完教材第 32 页后改问一般解法，系统仍可能索取教材。另一个问题是从最近的学生消息提取主题时，可能把“谢谢”当成检索词。

## 改动与验证方法

| 文件 | 改动 |
| --- | --- |
| agents/state.py、providers/llm_model.py、agents/nodes.py | 增加问题关系。明确换题时清空本轮传给生成和复核的历史，重新计算澄清次数。保留数据库对话记录。 |
| agents/policy.py、agents/prompts.py | 跳过常见寒暄，识别常见课堂任务。复杂表述交给分类模型，提示生成与审核按学科检查。 |
| services/agent_trace.py | 分类日志增加 relation，便于判断是否换题。 |
| providers/retrieval.py、agents/nodes.py | 原来先取五条再筛页码。现在对“第32页”这类数字页码扩大候选范围，保留原问页码，筛选后再截断。仍有可能漏掉候选范围外的内容。 |
| StudentChat.vue | 按已启用学科 ID 展示示例。当前本机启用了数学、语文、英语和化学，未调整教师权限或增设学科。 |

## 课堂回归案例

| 场景 | 预期行为 |
| --- | --- |
| 问导数后说谢谢，再要求举例 | 检索词包含导数 |
| 连续两次被要求补教材后改问一般解法 | 新题从零次澄清开始 |
| 语文辨析比喻和拟人 | 给出对比例句并说明依据 |
| 英语要求改否定句后补充 She likes apples. | 保留改写任务，检查助动词和动词原形 |
| 化学配平 Fe + O2 → Fe3O4 | 预期为 3Fe + 2O₂ → Fe₃O₄，检查原子数 |
| 物理、生物、历史、地理 | 分别检查单位和适用条件、过程与功能、原因与影响、区域与成因 |
| 指定教材后继续要求举例 | 缺少来源时保留资料限制 |
| 第六条候选才命中第32页 | 正确页码片段进入审核 |

在 prototype/api 执行 `python -m unittest discover -s tests`，共 70 项通过（含[路由测试](../prototype/api/tests/test_routing.py)与[上下文与格式测试](../prototype/api/tests/test_context_and_format.py)）。在 prototype/web 执行 npm run build 构建通过。

离线测试模拟了模型输出和检索候选，覆盖路由、上下文及复核输入。表中具体回答是人工验收参考。化学守恒等要求由提示词引导，尚无独立计算器验证。复杂换题依赖模型识别，未引入长期记忆或单独的问题表。
