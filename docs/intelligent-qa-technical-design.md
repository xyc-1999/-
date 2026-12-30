# 知问学堂技术文档

[项目首页](../README.md) · [部署与配置](deployment-and-config.md) · [接口与测试](backend-api-and-testing.md)

## 1. 一次提问经过哪些服务

```mermaid
flowchart TD
    UI[学生、教师和管理员的 Vue 页面] -->|提交请求| API[FastAPI 校验身份和权限]
    API -->|保存提问与任务| DB[(MySQL)]
    DB -->|读取待派送任务| D[dispatcher]
    D --> Q[Redis Streams 答疑队列]
    Q --> W[worker 运行 LangGraph]
    W -->|查找教材片段| V[(Milvus)]
    W -->|分类、生成与复核| M[模型服务或模拟实现]
    W -->|写入答案或教师任务| DB
    DB -->|读取消息与事件| API
    API -->|普通响应或 SSE 事件| UI
```

[根目录 Compose](../compose.yaml) 用同一个镜像运行五个后端进程。图中展示了答疑主流程。另有 `reconciler` 检查超时、任务租约和重试，`kb-worker` 独立处理教材。模拟检索使用内置样例，跳过图中的 Milvus 查询。

## 2. 什么时候回答，什么时候转教师

[LangGraph 流程](../prototype/api/app/agents/graph.py)连接各个[处理节点](../prototype/api/app/agents/nodes.py)。[分流规则](../prototype/api/app/agents/policy.py)结合题型、上下文、资料依赖和检索结果决定下一步。

```mermaid
flowchart TD
    A{理解问题并分类} -->|简单问候| P[发布消息]
    A -->|明确要求人工或涉及校务| H[尝试转教师]
    A -->|题干确有缺失条件| C{已达澄清上限？}
    C -->|是| H
    C -->|否| L[动态询问缺失条件] --> P
    A -->|独立通用知识且无需查库| V[生成通用草稿]
    A -->|学科或指定教材问题| R[按学科检索]
    R --> E{教材依据}
    E -->|充分| T[生成教材草稿并检查引用]
    E -->|冲突| H
    E -->|不足且仍可重试| X[改写检索词]
    X --> R
    E -->|仍不足| G{能否独立解答}
    G -->|缺资料或条件| C
    G -->|允许独立解答| V[生成通用草稿]
    G -->|通用模式关闭| H
    T --> B{复核}
    V --> B
    B -->|通过| P
    B -->|缺条件| C
    B -->|可修正| U[按原回答模式重新求解一次]
    U --> B
    B -->|无法核实或修正次数耗尽| H
    R -->|服务异常且无法独立解答| F[提示重试或主动转接]
    R -->|异常但明确可独立解答且无候选| V
```

- 硅基流动模式先区分追问与换题。举例追问沿用最近主题；整句可识别的一元一次方程按独立新题处理，跳过模型分类，仍需检索、生成与复核。见[分流示例](agent-routing-and-troubleshooting.md#11-基础分流检查案例)。
- 分类节点不提前拦截题干完整的学科问题：模型返回 `suggested_action="general_answer"` 且 `knowledge_dependency="independent"`（不涉及指定教材/校务）时，可直接跳过检索进入通用解答与复核；否则先检索知识库。详见[自主路由与防幻觉优化记录](agent-routing-and-troubleshooting.md#32-自主路由与防幻觉机制优化2026-12-19)。
- 评审与证据评估节点（`Assessment`、`VerificationResult`）使用独立系统指令与单条 JSON 输入，不回放多轮聊天记录或助手人设，并拦截占位词复读等异常草稿。
- 默认最多检索两轮，按版本和片段 ID 去重，数字页码请求扩大向量候选范围至至少 20 条的检索上限，先筛页码，再取最多五条送审。澄清最多两轮，每次发出提示后等待学生下一条消息。
- 通用解答要求有可用学科范围、题意完整且策略允许。翻译、定义和计算等题可以进入复核。通用答案没有教材引用。指定页码或原文缺失时不能用通用答案替代。
- 分类和通用初稿在格式错误或读取超时后可尝试有限的本地兜底，候选仍要复核。无法恢复的服务异常或任务超时会返回 failed，学生可重试或主动转接。详见[提示词与复核动作](agent-prompts.md)。转接未获确认时返回 `handoff_failed`。可在管理端按生成任务查看[节点记录](agent-routing-and-troubleshooting.md#2-管理端执行记录与故障排查)。

独立新题在分类后清除本轮旧上下文及澄清次数；追问与补充保留原生多轮对话历史，由分类节点生成消除指代的 `standalone_question` 供检索与生成使用，并结合追问线索防止误清空。后续演进规划（含三层长对话记忆与智能教师转接分诊）见[架构演进与迭代计划](architecture-roadmap.md)。详见[多学科路由与排查记录](agent-routing-and-troubleshooting.md)与[提示词与复核动作](agent-prompts.md)。

## 3. 教材如何进入检索范围

1. 管理员上传 TXT、Markdown 或 PDF。MySQL 保存文件与版本任务，教材队列传递任务标识和代次。
2. [教材处理进程](../prototype/api/app/workers/knowledge.py)调用[解析与切分模块](../prototype/api/app/services/textbook.py)。PDF 交给 MinerU，分片保留章节与可用的页码信息。
3. [向量模块](../prototype/api/app/providers/vectors.py)调用硅基流动生成向量，写入 Milvus 并读回核对。索引采用 HNSW 和余弦相似度。正文保存在 MySQL。
4. 管理员预览并发布版本。检索按发布版本、学科和向量空间筛选，再回查正文。新版待审核期间仍可使用已发布版。操作见[教材管理](knowledge-base.md)。

## 4. 登录、消息和教师接管

[前端路由](../prototype/web/src/router/index.js)提供登录、学生、教师和管理页面。后端根据登录会话、角色、资源归属和教师任教学科校验权限。学生班级只用于个人资料展示。

[会话接口](../prototype/api/app/routes/sessions.py)接收提问。普通模式在等待窗口内尝试返回结果，流式模式通过 SSE 分段发送审核通过的答案。刷新后可读取历史。生成前按会话、版本和原始提问顺序读取上下文，重试不会读取后续消息。清空会话会更新版本，防止旧任务把结果写回新会话。

### 从提问到看到答案

1. 学生提交问题后，[等待提示](../prototype/web/src/components/AnswerPending.vue)显示发送、思考或重试状态。用户启用减少动态效果时，圆点保持静止。
2. [答疑任务](../prototype/api/app/workers/runner.py)在同一任务内复用硅基流动聊天请求的 HTTP 连接，任务结束时关闭客户端。第二轮检索后，若筛选出的非空教材片段和顺序与上轮完全相同，[证据评估节点](../prototype/api/app/agents/nodes.py)沿用上轮结论。新问题会重新评估，生成的答案仍须单独复核。
3. 收到审核通过的正文后，[流式展示](../prototype/web/src/composables/useChat.js)每 30 毫秒追加至少 12 个字符或当前累计正文的二十分之一（向上取整，取较大值，剩余不足时全部显示）。这只影响阅读时的播放速度。教材答案下方另列[来源和摘句](knowledge-base.md)。

排查响应慢时，分别记录提交到首字、首字到显示完毕的耗时。首字等待包含排队、检索和模型处理，可对照任务节点记录定位。单次模型生成和复核时间不能代表用户端总耗时。

教师在[答疑队列](../prototype/api/app/routes/handoffs.py)领取任务，首次回复前可以退回。教师回复保留在学生原会话中，标记解决后下一次提问恢复 AI 答疑。

## 5. 从现象定位代码

| 现象 | 先查哪里 |
| --- | --- |
| 页面能打开，提问一直排队 | [任务调度与消费](../prototype/api/app/workers/runner.py)及 dispatcher、worker 日志 |
| 已导入教材却没有引用 | 检查检索模式、学科、发布状态和 [检索结果](../prototype/api/app/providers/retrieval.py) |
| 答案已生成，页面未更新 | [事件接口](../prototype/api/app/routes/events.py)和[前端订阅](../prototype/web/src/composables/useEvents.js) |
| 需要核对表结构或数据库连接 | [建表脚本](../prototype/api/app/schema.sql)和[存储配置](../prototype/api/app/storage.py) |
