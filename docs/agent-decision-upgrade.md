> 本文记录早期版本。后续新增了应用层分类、复核、重试、检索合并和管理员执行记录，见[当前实现](agent-policy-implementation.md)。

# 第二阶段 Agent 判断机制与排障记录

2026-12-15 · 已更新实际项目并重建 API、Worker、Reconciler。

## 这次解决什么问题

原流程把两次检索都没有结果直接判为需要教师。教材库为空时，学生问面积公式也会触发转接。现在将“教材能否支持回答”和“问题能否独立求解”拆开判断。学生只能看到通过检查的最终内容。

```mermaid
flowchart TD
  A[学生发送问题] --> B{判断意图}
  B -->|要求教师或明确校务安排| H[请求教师接管]
  B -->|纯问候| W[回复问候]
  B -->|缺少题干| C[最多追问两轮]
  C -->|已补充| B
  C -->|仍缺条件| H
  B -->|学科问题| D[按授权学科检索教材 最多两次]
  D -->|充分| E[核查草稿与引用]
  E -->|通过| F[教材答疑 附引用]
  E -->|失败| H
  D -->|冲突或故障| H
  D -->|未命中或不充分| G{通用题且条件完整吗}
  G -->|否| H
  G -->|是| I[生成通用草稿并另发请求复核]
  I -->|通过| J[通用知识 无教材引用]
  I -->|首次不通过| K[重新求解一次]
  K --> I
  I -->|再次不通过| H
```

## 边界与实现

- 真实模型分类新增 general，缺省为 false。只有 course、有效学科范围、明确允许通用解答且通过应用层规则才进入通用分支。指定页码、原文、实时信息和相关追问受限。模拟模型保持保守行为。
- 通用生成只接收题目、最近两条学生历史和可选的上次失败草稿。复核单独调用 LLM_VERIFIER_MODEL，未指定时沿用聊天模型。拒绝虚构来源、承诺等内容。两次未过记录 answer_verification_failed。服务异常走原故障处理。复核可能重复同一模型的错误，不能保证答案全对。
- 教材分支继续检查引用 ID，发布前核对版本和权限。失败不改走通用分支。学生主动转接沿用 student_requested。明确校务安排新增 school_information。转接成功后才提示进入队列。
- 新增 MySQL 表 answer_kinds，主键为消息 ID。API 启动时按 schema.sql 建表，部署时先完成初始化再启用新版 Worker。流式增量、历史和生成快照增加 answer_kind，可为 textbook、general、clarify、greeting。旧消息为空时沿用原显示。没有新增依赖或必填环境变量。

## 文件清单

| 目录 | 文件与改动 |
| --- | --- |
| prototype/api/app/agents | state.py 定义状态和通用草稿，tools.py 扩展模型接口，nodes.py 实现分流与复核，graph.py 增加两节点和重试边 |
| prototype/api/app/providers | llm_model.py 添加分类、生成和审核提示，mock_model.py 补齐模拟接口 |
| prototype/api/app | schema.sql 新增类型表，workers/runner.py 同事务写入并发送类型，services/domain.py 解释原因并在转接时重置追问次数 |
| prototype/api/app/routes | sessions.py 返回历史类型，generations.py 返回快照类型及转接说明 |
| prototype/web/src | answerLabel.js 统一标签，composables/useChat.js 保存流式类型，components/ChatMessage.vue 和 pages/StudentChat.vue 展示标签并更新提示，pages/TeacherDesk.vue 翻译原因码 |
| prototype/api/tests | test_general.py 增加十个分支测试，smoke_knowledge.py 明确要求依据教材，smoke_backend.py 使用主动转接测试教师流程 |
| 文档 | README.md 增加入口，docs/intelligent-qa-technical-design.md 更新流程图、转接条件和验收标准，本文件记录过程 |

## 问题与验证

1. 空库导致普通题全部转接。检查 after_assessment 后将无结果和证据不足接到通用资格判断，保留冲突、错误和教材核查失败的硬限制。模拟不相关教材，验证通用答案不带这些引用。
2. 同一句“这题怎么做”两次实测分别得到澄清和无法处理。对没有历史或正在澄清的常见短句先做程序判断，复测得到 clarify。已有完整历史时交模型结合上下文理解。
3. “我们学校明天几点放学”曾被要求补题干。增加学校范围与安排关键词组合，复测得到 school_information，零次检索。关键词有覆盖范围限制，复杂表达仍需抽样检查。
4. 旧联测用普通面积题检查教材下架，通用回答会干扰判断。改成限定教材的问题，保留对下架后不能引用该教材的检查。
5. 当前会话无法写入目标项目，在独立副本实现并生成补丁。随后已将代码同步到实际项目并更新 Docker 服务。

在副本 prototype/api 执行 python -B -m unittest discover -s tests，23 项通过。prototype/web 执行 npm.cmd run build 成功，已有 Login.vue 同时使用静态和动态导入的提示。

硅基流动真实模型配合模拟检索和内存转接记录测试，三角形面积返回底乘高除以二，2x+3=9 返回 x=3，两题均标为 general，未创建转接。短问和校务问题按上述规则复测。没有写入真实教师队列。

待部署后验证 MySQL 建表、Redis 任务、Milvus 教材发布与下架、浏览器刷新后标签一致性及教师领取。未运行完整端到端联测，以上样例不能估算总体误转率。

## 英语翻译误转教师复盘

学生输入“i am teacher怎么翻译”。原 Worker 缺少通用节点，数据库记录 english、handed_off、provider_unavailable。Worker 日志有 AgentDecision 格式无效告警，未关联请求 ID，无法断定该告警属于本次请求。旧 runner.py 将转接消息保存成 cancelled，导致界面显示已取消。

- providers/llm_model.py 对明确的短英文翻译请求直接构造课程意图，保留检索与复核。其他分类遇到格式异常可重试一次。教材答案中单独出现“老师”“教师”不再直接被拒。
- workers/runner.py 保留 handed_off 状态，前端隐藏空白消息并展示转接通知。历史记录未回写。
- tests/test_general.py 新增三种翻译问法的回归测试。实际项目 24 项单测通过，前端构建通过，API 就绪，answer_kinds 表可查询。
- 在重建的 Worker 中使用英语范围、硅基流动和 Milvus 配置运行原句，得到 general 和“我是老师”。发布与转接使用内存记录，未通过学生浏览器完整发送，未改变原会话。模型本次没有主动补充规范写法 I am a teacher.
