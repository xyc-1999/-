# 中小学课程智能问答系统技术设计

文档状态：原型技术设计，供开发与评审使用。  
版本：0.4  
设计日期：2026-12-10  
实现状态核对日期：2026-12-14  
产品依据：[智能问答系统产品需求文档](../智能问答系统.md)

本设计面向学生学习答疑、教师接管和后台管理，目标是先完成可运行、可演示、可测试的产品原型，再通过约定接口接入真实模型、教材知识库和教师服务。首期优先验证交互流程和业务边界，不将模拟效果作为真实问答质量或生产容量的证明。

本版核心流程是：**学生先与 AI 对话 → AI 判断问题并调用课程知识检索工具 → 有充分依据才答题 → 无法可靠回答时自动转教师 → 教师回复回到同一聊天窗口。** 前端采用 **Vue 3 + JavaScript**，不要求 TypeScript。

数据与任务基础设施统一调整为 **MySQL + Redis Streams + 独立 Worker**。MySQL 保存可信的业务记录；Redis Streams 负责后台任务排队；Worker 从队列取任务并运行 RAG Agent。LangGraph 管理一道题内部的处理步骤，Redis 管理多道题如何排队与分配，两者职责互补。

真实教材向量库统一采用 **Milvus**，通过 PyMilvus 适配器接入。MySQL 保存教材正文、版本与权限，Milvus 保存向量和检索过滤字段，Redis 负责入库与问答任务派送。仍保留首期模拟原型边界：日常演示可使用 mock 检索，Milvus 集成验证独立启用，不因更换选型而自动调用付费嵌入模型。

阅读建议：先看第 3.2 节的系统分工图、第 7.1 节的问答流程图和第 13.4 节的 MySQL/Redis 排队图，再看第 3.3 节的中文目录说明。数据库和 API 细节可在理解业务流程后阅读。

## 1. 设计依据与交付范围

### 1.1 已确认的决策

| 决策 | 结论 | 对设计的影响 |
| --- | --- | --- |
| 技术栈 | 重新设计 | 不以现有企业 Agent 项目的框架组合为约束 |
| 前端 | Vue 3 + JavaScript | 使用 `.vue`、`.js` 文件，不要求编写 TypeScript |
| 问答方式 | 大模型驱动的 RAG Agent | AI 理解对话、使用检索工具；课程答题必须通过证据检查 |
| 不能解决的问题 | 自动转接教师端 | 知识不匹配、依据不足或校验不通过时，不输出猜测性答案，不虚构教师承诺 |
| 数据库 | MySQL | 原型与后续环境采用同一数据库体系，不再引入 SQLite 或 PostgreSQL 迁移路线 |
| 向量库 | Milvus | 作为真实检索的目标实现；Chroma 仅是现有代码的历史情况，不作为新方案依赖 |
| 任务队列方案 | 建议采用 Redis Streams 消费组 | 首期即验证独立 Worker、确认、重试与恢复；具体参数属于本设计建议 |
| 首期范围 | 先做原型 | 模型回答、教材检索和教师接入可采用模拟实现 |
| 后续能力 | 在文档中定义接口与扩展方案 | 通过适配器替换模拟服务，保留页面和领域模型 |
| 输出 | Markdown，英文文件名 | 本文为 `intelligent-qa-technical-design.md` |

本文中的“必须”约束本设计的实现；“建议”是可调整的工程选择；“待确认”不视为已批准的产品需求。除上表以外的新增方案均为技术建议。

### 1.2 原型与后续阶段

| 能力 | 原型交付 | 后续真实接入 |
| --- | --- | --- |
| 学生端 | 首页、会话、多学科选择、普通与流式回答、停止、重试、清除 | 正式身份、跨设备同步、真实模型 |
| 知识问答 | 同一 Agent 状态图、模拟模型与检索；增加可独立运行的 Milvus 集成验证方案 | 真实模型、获授权教材与 Milvus 检索评测；保留自动转教师规则 |
| 教师端 | 演示教师领取任务、手动回复、学生端实时接收 | 正式教师账号、任教学科授权、排班与服务时限 |
| 管理端 | 学科启停、状态页、脱敏日志导出、示例指标 | 监控平台、真实告警通道、教材发布审核 |
| 数据 | MySQL 持久化，使用虚构演示数据；Redis 保存任务派送与短期加速数据 | 同一 MySQL 体系补充备份、保留与删除策略 |
| 运维 | 本地 MySQL + Redis、API 与独立 Worker；初始化数据和队列故障验收 | 分环境部署、Worker 扩容、容量测试与恢复演练 |

首期不接入真实学生数据，不自动调用付费模型，不声称已完成 OCR、拍照搜题、语音问答或移动 App。这些能力不属于原 PRD 的明确范围；如需要，应单独补充交互和验收标准。

“AI 先接待”描述目标产品的交互顺序；当前支持显式 mock 与硅基流动 openai_compatible。answer_modes 表按助手消息记录入队时的模式，旧消息按 mock 显示。模拟模式必须经过同一套 Agent 节点与规则，不以几条页面假数据代替转接链路。演示只能证明流程成立；真实模型的效果要在接入后评测。

### 1.3 开发范围

在本项目目录内依据本设计独立开发。最初第 10 章仅作为 API 契约声明；后续用户明确要求实现完整后端原型后，本目录已据此补齐 API、Agent、MySQL/Redis 队列、教师接管和管理端业务。当前实现边界以第 1.2 节“原型交付”为准；真实模型、Milvus 检索和真实教材入库仍属于后续接入，不得视为已完成。

## 2. PRD 缺口与建议处理方式

| 编号 | 缺口或冲突 | 建议口径 | 确认时点 |
| --- | --- | --- | --- |
| D01 | 产品标题面向中小学，背景仍描述 IT 教育 | 按中小学课程组织学科；保留编程作为可配置学科 | 真实教材接入前确认学段、年级、教材版本 |
| D02 | 身份管理 | MySQL 账号密码与服务端会话 | 已接入 |
| D03 | 响应时间分别出现小于 2、3、5 秒 | 区分普通回答完成时间和流式首段时间，见第 11 节 | 性能验收前 |
| D04 | 历史倒序与聊天阅读顺序存在歧义 | 会话列表最近活跃倒序；消息接口默认倒序分页，聊天区按时间正序显示 | 原型按此验证，可评审调整 |
| D05 | “清空历史”和“删除会话”未区分 | 提供两个独立动作；清空保留会话，删除移除会话入口 | 原型按此验证 |
| D06 | 无法回答的判定方式未定义 | 已按审阅意见明确为自动转教师；特定资料缺失、复核失败或必要服务不可用时触发，见第 7.5 节 | 策略已明确；真实接入前校准判断效果 |
| D07 | 没有教师任务分配、无人在线和回复送达定义 | 任务队列、领取、排队、回复、解决与离线补取均建模 | 排班接入前确认服务承诺 |
| D08 | 知识来源、更新审核和引用未定义 | 原型用标注的示例资料；真实接入采用文档版本和发布审核 | 真实教材接入前 |
| D09 | “问题理解准确率大于 85%”缺少测试口径 | 建立人工标注题集，将意图理解、检索召回和答案正确性分别评估 | 质量验收前 |
| D10 | 中小学场景未覆盖公式与特殊内容 | 首期支持文本、Markdown、代码和 LaTeX 公式；图片题与 OCR 单列后续需求 | 原型阶段确认公式展示效果 |
| D11 | 未定义反馈、纠错和运营分析 | 补充点赞、点踩、纠错理由和基础聚合指标 | 原型提供最小闭环 |
| D12 | “7×24 小时”未区分系统与教师服务 | 系统按全天可访问设计；人工服务时段独立配置 | 正式发布前 |
| D13 | 原文编号从 2.3.2 跳到 2.3.4 | 保留原 PRD 编号映射，不推断存在 2.3.3 功能 | 无需阻塞原型 |
| D14 | 历史保存时长、数据导出和删除范围未定义 | 原型保留到清除或重置；真实环境参数必须单独确认 | 真实数据接入前 |

## 3. 技术栈与总体架构

### 3.1 技术选择

| 层次 | 原型建议 | 选择理由与扩展边界 |
| --- | --- | --- |
| 前端 | Vue 3、JavaScript、Vite | 三个工作台用 Vue 单文件组件开发；使用 `<script setup>`，不设置 `lang="ts"` |
| 路由与状态 | Vue Router、Pinia、Vue Composables | Router 负责页面切换；Pinia 保存身份与会话状态；组合式函数封装请求和事件订阅 |
| 界面 | Element Plus、独立 CSS | 复用表单、弹窗、抽屉和表格；聊天区单独设计；逐项验证无障碍交互 |
| 内容渲染 | markdown-it、KaTeX、DOMPurify | Markdown 与公式由 Vue 组件封装；禁用原始 HTML，渲染结果净化并限制公式能力 |
| 后端 | Python、FastAPI、Pydantic | 清晰的请求校验、HTTP API 与流式响应 |
| RAG Agent 编排 | LangGraph 状态图 + 大模型工具调用接口 | 明确组织理解、检索、证据检查、答题校验与转教师；原型也运行同一状态图 |
| 数据访问 | SQLAlchemy 异步访问、aiomysql 驱动、Alembic 迁移 | API 与 Worker 使用独立连接池；MySQL 事务短小，不跨模型调用持锁 |
| 业务数据库 | MySQL，建议以 8.4 系列为兼容性验证基线 | 原型与生产统一；使用 InnoDB、utf8mb4、事务、行锁和唯一约束 |
| 队列与协调 | Redis Streams、redis-py 异步客户端 | 消费组分配后台任务，显式 ACK、超时接管；不以 Pub/Sub 代替可靠队列 |
| 后台执行 | 独立 Python Worker、Dispatcher、Reconciler | Worker 执行 Agent；Dispatcher 派送 MySQL Outbox；Reconciler 修复遗漏和超时 |
| 教材向量检索 | Milvus Standalone、PyMilvus；日常原型默认 mock | MySQL 保存事实数据与发布指针，Milvus 负责向量相似检索；后续扩容另行评估分布式部署 |
| 文本嵌入 | 独立 EmbeddingProvider 适配器 | 将问题与教材转为同一模型空间的向量；不假定聊天大模型同时提供嵌入接口 |
| 模型与检索 | 自定义模型与检索 Provider；默认 Mock 实现 | Agent 调用统一接口，后续替换真实模型和知识库适配器，不改业务状态机 |
| 实时传输 | 生成任务与事件订阅分离，SSE | 创建动作幂等，订阅重连不会再次发起回答 |
| 测试 | pytest、Vitest、Playwright | 覆盖服务逻辑、组件与跨角色端到端流程 |
| 后续基础设施 | 对象存储、监控平台与高可用数据库/Redis 部署 | 首期已使用 MySQL、Redis 和独立 Worker；真实文件与高可用能力后续引入 |

以上为技术组合建议。开发启动时选择经兼容性与依赖审查确认的具体版本并提交锁文件；本文不将现有仓库版本视为新原型的依赖基线，也不声称某个版本是当前最新版本。

原型建议单机运行一套 MySQL、Redis、一个 API 进程、一个 AI Worker 与一个调度进程。业务不依赖进程内状态维护唯一性，测试时增加第二个 Worker 验证竞争与恢复。上线多实例前仍需压测，不能把“能启动多个进程”等同于已具备生产容量。

Redis Streams 采用明确的读、确认、接管机制；本设计直接使用 redis-py 封装这套机制，不再叠加 Celery/RQ 来管理同一批任务。后续若改用任务框架，应整体替换队列适配器并重新验证语义，避免两套重试与确认逻辑重复执行。

Vue 是前端框架，JavaScript 是开发语言，两者可以直接组合。库本身带有 TypeScript 类型声明不会要求业务代码使用 TypeScript。前端通过后端 OpenAPI、JSON Schema、运行时校验和 JSDoc 注释约定数据结构，业务源码不生成或依赖 `.ts`、`.tsx` 文件。

### 3.2 系统分工图

可以把整个系统理解成一个线上答疑教室：页面是学生和教师使用的窗口；后端是安排流程的教务人员；AI 大模型负责理解与组织语言；知识库保存课程材料；教师处理 AI 无法可靠解决的问题。

![系统分工图：页面、后端、AI 与教师服务，以及资料和数据的关系](assets/qa-system-overview.png)

图中从上到下表示请求进入系统后的分工，不代表每个问题都要执行所有模块。AI 的判断顺序单独画在第 7.1 节，避免把页面结构与答题决策混在一起。

| 图中模块 | 用白话解释 | 负责什么 | 不负责什么 |
| --- | --- | --- | --- |
| Vue 学生页面 | 学生的聊天窗口 | 提问、看答案和来源、查看转接状态 | 不直接持有模型密钥或决定能否答题 |
| Vue 教师页面 | 教师的待答题工作台 | 领取问题、读上下文、回复学生 | 不能读取未授权学生的全部历史 |
| Vue 管理页面 | 管理员的控制台 | 学科、教材发布、运行状态与导出 | 不替代教师进行教学确认 |
| FastAPI 后端入口 | 请求接待处 | 查身份、验权限、接收问题、建立任务 | 不把所有请求直接转发给大模型 |
| RAG Agent | 负责安排查资料和答题步骤的程序 | 调用模型、调用工具、执行检查、选择答题或转教师 | 不能绕过后端设定的答题条件 |
| AI 大模型 | 能理解对话、组织解释的语言能力 | 判断意图、建议检索词、基于证据写草稿 | 模型“觉得自己会”不能代替知识依据 |
| 课程知识库 | 经整理的教材资料室 | 返回与学科、年级和问题相关的资料片段 | 它不是学生历史，也不会自己跟学生聊天 |
| Milvus | 资料室中按含义找片段的索引 | 保存片段向量和过滤字段，返回候选片段 ID | 不决定是否有权限、是否已发布，也不直接生成答案 |
| 会话数据库 | 聊天和任务的记录本 | 保存问题、已发布答案、教师任务和事件 | 不将内部草稿视为已回答内容 |
| MySQL Outbox | 与任务一起写下的待派送记录 | 保证任务被保存后，派送动作仍可重试 | 不直接执行大模型调用 |
| Redis Streams | 后台任务的排队大厅 | 按消费组把任务交给 Worker，保留未确认投递 | 不代替 MySQL 判断问题是否已回答或教师是否领取 |
| 独立 Worker | 从排队大厅领单干活的程序 | 执行 LangGraph、检索、审核与转接 | 不持有学生浏览器连接，也不绕过事务规则 |
| 教师接管服务 | 把问题交到教师端的派单程序 | 创建任务、控制领取、将教师回复送回原会话 | 不承诺某教师在线或多久答完 |

RAG Agent 与大模型不是同一件事：大模型提供理解与生成能力，Agent 程序决定何时调用它、给它哪些工具，并对结果设置边界。检索与转教师都由后端真正执行，不能只靠提示词让模型说“我已经转接”。

### 3.3 带中文说明的原型目录

你截图中的内容是“项目文件放在哪里”的目录树。下面保留英文文件名方便开发，但每个目录都补上中文职责，并列出关键文件。它与上面的运行架构图用途不同。

```text
prototype/
├── web/                          # 前端：学生、教师、管理员打开的网页
│   ├── src/
│   │   ├── main.js                # Vue 应用启动入口
│   │   ├── App.vue                # 网页最外层框架
│   │   ├── router/index.js        # 决定某个网址显示哪个页面
│   │   ├── pages/
│   │   │   ├── StudentChat.vue    # 学生聊天页面
│   │   │   ├── TeacherDesk.vue    # 教师领取与回复页面
│   │   │   └── AdminConsole.vue   # 管理页面
│   │   ├── components/
│   │   │   ├── ChatMessage.vue    # 展示一条问题或答案
│   │   │   ├── CitationList.vue   # 展示教材来源
│   │   │   └── HandoffStatus.vue  # 展示排队、接管和回复状态
│   │   ├── stores/               # Pinia：共享身份与会话状态
│   │   ├── composables/
│   │   │   ├── useChat.js        # 封装发送、停止和消息更新
│   │   │   └── useEvents.js      # 接收后端持续推送的事件
│   │   └── api/
│   │       ├── client.js         # 封装 HTTP 请求与错误处理
│   │       └── contracts.js      # 运行时数据检查与 JSDoc 说明
│   ├── package.json              # npm 脚本与依赖清单
│   ├── package-lock.json         # 安装版本锁定
│   ├── vite.config.js            # Vite 开发与打包配置
│   └── tests/                    # 计划存放前端测试，目前无测试文件
├── api/                          # 后端：在服务器安排和执行业务
│   ├── app/
│   │   ├── main.py               # 启动 FastAPI
│   │   ├── routes/               # 接收网页请求，对应 API 地址
│   │   ├── auth/                 # 身份、角色与数据权限检查
│   │   ├── schemas/              # 规定请求和响应的数据格式
│   │   ├── agents/
│   │   │   ├── graph.py          # LangGraph：连接整套答疑流程
│   │   │   ├── state.py          # 本轮问题、证据和处理状态
│   │   │   ├── nodes.py          # 理解、检索、检查、答题、转接节点
│   │   │   └── tools.py          # Agent 允许使用的检索与转接工具
│   │   ├── services/             # 会话、教师任务与消息推送规则
│   │   ├── providers/
│   │   │   ├── mock_model.py     # 原型用模拟大模型
│   │   │   ├── llm_model.py      # 硅基流动意图识别、起草与复核
│   │   │   ├── retrieval.py      # 示例检索与 Milvus 检索的统一接口
│   │   │   ├── milvus_store.py   # PyMilvus 查询、upsert、索引与加载适配
│   │   │   └── embeddings.py     # 生成并校验教材和问题向量
│   │   ├── repositories/         # 统一读写数据库
│   │   ├── models/               # 数据表定义
│   │   ├── queue/
│   │   │   ├── streams.py        # Redis Streams 读写、ACK 与接管
│   │   │   └── envelopes.py      # 队列任务消息格式，不放完整聊天内容
│   │   └── workers/
│   │       ├── ai_worker.py      # 读取 AI 队列并运行 LangGraph
│   │       ├── dispatcher.py     # 把 MySQL Outbox 派送到 Redis
│   │       └── reconciler.py     # 回收过期租约，修复漏派与超时任务
│   ├── migrations/               # 记录数据库结构如何升级
│   ├── fixtures/                 # 演示账号、教材片段和测试问题
│   └── tests/                    # 后端、权限和 Agent 流程测试
├── compose.yaml                  # 建议新增的 MySQL、Redis 与应用编排
├── compose.milvus.yaml           # 可选真实向量集成环境及其配套依赖
└── README.md                     # 环境、启动方式和演示步骤
```

例如：学生点击发送 → `useChat.js` 调用后端 → `routes/` 校验并把问题、任务和 Outbox 写入 MySQL → `dispatcher.py` 把任务放入 Redis → `ai_worker.py` 取任务并运行 `agents/graph.py` → 答案或教师任务写回 MySQL → `useEvents.js` 接收状态 → Vue 更新学生页面。

该目录是目标分层建议；当前原型后端已在 prototype/api/app/ 实现。Vue 三个工作台已在 [prototype/web](../prototype/web/README.md) 实现。真实模型、Milvus 检索和教材入库适配器仍待开发。实际文件以仓库目录清单为准。`.vue` 是 Vue 页面或组件；`.js` 是 JavaScript 逻辑；`.py` 是 Python 后端代码。

## 4. 角色与权限

| 角色 | 可执行操作 | 访问边界 |
| --- | --- | --- |
| 学生 | 管理自己的会话、提问、停止回答、申请人工、反馈 | 只能读取自己的消息、任务和通知 |
| 教师 | 查看授权学科待接任务、领取、回复、标记解决 | 排队列表仅提供必要摘要；完整上下文限定已领取或获授权任务 |
| 管理员 | 管理学科、演示知识目录、监控与脱敏导出 | 查看完整对话需额外授权并记录审计 |

预置账号使用独立密码，服务端校验角色与权限。见[账号登录说明](account-login.md)。

正式环境关闭演示身份接口，接入机构账号或独立账号系统。浏览器优先使用同源、安全 Cookie 会话；写接口校验 CSRF；不在 URL 中放凭证。是否采用单机构或多机构模式待确认；本方案首期按单机构实现，未来多机构需要贯穿数据库、对象存储和检索层的租户隔离。

## 5. 页面与交互设计

**实现状态（2026-12-14）**  以下各节描述设计和验收要求。当前页面按登录身份进入 `#/student`、`#/teacher` 或 `#/admin`。Vite 将浏览器请求转发到 FastAPI。学生端通过 Fetch 订阅 SSE，教师端每 5 秒刷新队列和上下文，管理端每 30 秒刷新健康状态与任务统计。两个轮询页面隐藏时均暂停刷新。

当前管理页支持真实教材上传、分片预览与发布，学科列表只返回启用项，错误统计显示生成失败次数。完整知识目录、通用错误监控与故障注入仍待实现。第 15 章为验收清单，已验证范围和待测项见[前端联调记录](../prototype/web/README.md)。

### 5.1 学生工作台

1. 首次进入创建一个本地空白视图；第一次提问前由后端创建会话。刷新后读取后端会话列表。
2. 左侧显示最近活跃的会话，可新建、切换、清空和删除。移动端改为可关闭抽屉。
3. 聊天区按时间正序呈现；向上滚动读取更早消息，加载后保持原可见位置。
4. 输入区提供学科多选、回答模式、发送和停止。中文输入法组合输入期间按 Enter 不发送；Shift+Enter 换行。
5. 答案展示内容、来源、回答者、状态与时间。模拟回答和示例来源有可见标识。
6. 无法可靠答题时自动转教师，并显示后端实际确认的排队或接管状态；任务创建失败则明确提示转接未成功，不显示猜测性答案。用户仍可主动申请人工或停止当前任务。

发送流程应保持在“选择学科（可选）→输入→发送”的三步以内。会话切换、取消和后台回复按稳定 ID 更新数据，禁止简单追加到当前聊天区最后一条消息。

### 5.2 教师工作台

提供待接队列、我的任务、会话上下文和回复框。演示教师可从另一浏览器会话登录，手动接收学生任务并发送回复，以验证真实前后端链路；该演示不代表已接入正式教师平台。

领取由服务端原子更新完成；多人争抢只有一人成功。排队提示同时展示当前状态和服务时段，不编造预计等待时间。无人接单时允许学生保留任务或取消。

### 5.3 管理工作台

提供学科启停与排序、模拟知识目录、运行状态、错误计数、人工任务数量和脱敏日志导出。原型可注入故障以验证告警规则，但界面必须标识演示数据。

知识管理使用真实上传和独立 KB Worker，完成索引后由管理员审核发布。

## 6. 会话与消息规则

### 6.1 生命周期

会话状态：`active`、`human_pending`、`human_active`、`deleted`。会话另有递增 `revision`，用于清空后隔离旧任务和旧事件。

生成状态：`queued → running → completed | handed_off | cancelled | failed`；短暂技术故障可由 `running → retry_wait → queued`，`retry_wait` 属于仍占用本会话 AI 槽位的非终态。`handed_off` 表示 AI 已停止答题且教师任务已成功创建，具体排队状态由 `handoff` 记录。终态不可逆，`finish_reason` 单独区分正常结束、达到长度限制等情况。

消息角色：`user`、`assistant`、`teacher`、`system`；消息状态：`pending_review`、`streaming`、`completed`、`cancelled`、`failed`。`system` 用于后端生成的实际转接状态通知，不作为高权限提示词回放给模型。模型提示词、内部工具参数和内部推理不作为学生消息展示或导出。未通过检查的答案草稿不进入学生历史、事件订阅或普通日志。

### 6.2 并发、幂等与重试

- 不同会话可并行；同一会话最多一个未结束 AI 生成任务，包含 queued、running 和 retry_wait。通过 MySQL 会话活动槽位与行锁保证，不依赖 Redis 锁作为最终判断。
- 发送请求携带 `Idempotency-Key`。同一用户、操作和键在建议 24 小时窗口内返回同一结果；键相同而请求体不同返回 `409 IDEMPOTENCY_CONFLICT`。
- 同会话重复发送不同任务返回 `409 GENERATION_IN_PROGRESS`，不静默打乱对话顺序。
- 重试创建新的 `generation_id` 和助手消息，引用原 `user_message_id`，不重复插入同一条用户消息。原失败记录保留。
- 模型上下文保留真实角色；不得将历史教师或助手消息全部转换为用户消息。按令牌预算选取历史，长对话摘要标记为派生数据。
- 用户重发请求由 `Idempotency-Key` 去重；Dispatcher 重派和 Worker 重投由 `task_id`、派送轮次、任务状态与执行令牌处理。网络层幂等与队列幂等是两层机制，不能相互替代。

### 6.3 停止、清空与删除

检索、草稿生成或检查期间，停止接口先在 MySQL 将 queued、running 或 retry_wait 任务原子标记为 `cancelled`、失效执行令牌并释放活动槽位，再尽力中止上游调用，废弃未发布草稿。Redis 可发送取消提示以降低延迟，但任务执行与最终提交必须再次检查 MySQL 状态，迟到结果不能发布。排队消息不要求立即从 Stream 删除，Worker 读到后识别终态并确认即可。关闭页面本身不等于明确停止，避免短暂断网误取消任务。

审核通过并已提交完整答案后，生成任务已经是 `completed`。此时“停止”只停止前端分段展示，不能把完成状态改回 cancelled；页面可显示“已停止逐段展示，可查看完整答案”。停止接口返回真实终态，刷新仍可读取完整审核答案。此规则区分“停止生成”和“停止播放”，避免已保存完整答案却被标成生成失败。

清空在一个事务中递增会话 `revision`，隐藏旧消息、取消运行任务、关闭未结束的人工任务，并写入刷新事件。所有 AI 与教师写入都必须检查会话状态和 `revision`；旧任务即使晚返回也不得恢复历史。删除执行相同隔离操作，并将会话设为 `deleted`。

原型清空可采用逻辑删除以便调试；界面清除成功只在后端事务提交后显示。正式环境必须明确逻辑隐藏、存储删除、日志和备份过期的区别，另行配置物理清理任务。

## 7. RAG Agent 问答与知识库设计

### 7.1 学生提出问题后发生什么

RAG 的意思是“先找资料，再结合资料回答”；Agent 的意思是“能理解任务、决定使用哪些工具并安排处理步骤的程序”。本系统把两者结合：AI 先理解学生的自然语言问题，必要时澄清，随后用课程检索工具查找依据；后端规则决定是否允许发布答案，教材不足时按 7.5 节分流。

**“先与 AI 对话”不代表先把未经检查的答案发给学生。** AI 可以先理解问题、询问必要条件；课程答案只有检索与校验通过后才能展示。原型用模拟模型运行同一流程，后续接入真实模型保持此规则。

当前实现见[五阶段改造与执行记录](agent-policy-implementation.md)。规则与模型共同判断题型及资料依赖，general=false 不再单独否决通用回答。

逐步阅读：

1. 学生在同一聊天窗口提问，后端保存问题和本轮任务。
2. AI 读取本轮问题与必要历史，判断是纯问候、需要澄清，还是课程答题。纯问候可直接回应；不具备答题条件时可先问清题干，不猜条件。
3. 对课程问题，Agent 要求调用 `search_course_knowledge`。AI 可提出检索词和所需知识点，工具在服务端限定的学科和权限范围内执行。
4. 检索后检查是否真正匹配题意、覆盖必要知识、来源有效且没有关键矛盾。“返回了几条相似文字”不等于能回答。
5. 匹配不足时可进行最多一次针对性改写检索。仍不足时，仅符合条件的通用题可单独生成和复核。工具失败转教师。
6. 有充分依据时，AI 写内部草稿，再检查引用和关键结论的支持情况。检查通过才发给学生；不通过直接转教师。
7. 教师收到问题、必要上下文、已查资料和转接原因，在教师端领取并答复。回复回到原聊天窗口；学生不必重新描述问题。

下面是同一流程的可编辑 Mermaid 图。

```mermaid
flowchart TD
    Q[1 学生在聊天窗口提问] --> L[2 AI 理解问题和对话上下文]
    L --> I{属于哪种情况}
    I -->|纯问候| G[友好回应]
    I -->|缺少题干条件| C[询问必要条件 不猜答案]
    C -->|学生补充后| L
    I -->|课程答题| R[3 Agent 调用课程知识检索工具]
    R --> E{4 资料是否充分匹配}
    E -->|不足且还有重查机会| R2[调整关键词 最多重查一次]
    R2 --> R
    E -->|充分| D[5 AI 根据资料写内部草稿]
    D --> V{6 引用和关键结论检查通过吗}
    V -->|通过| A[发布答案与教材来源]
    I -->|主动请求或明确校务安排| H
    E -->|资料不足且重查结束| B{可独立求解的通用题吗}
    B -->|否| H
    B -->|是| N[生成通用答案并单独复核]
    N -->|通过| Y[发布通用知识 无教材引用]
    N -->|首次未通过| N
    N -->|第二次未通过| H
    E -->|冲突或服务故障| H[7 后端自动建立教师任务]
    V -->|不通过| H
    H --> OK{任务是否创建成功}
    OK -->|成功| P[显示正在等待教师 不承诺时间]
    OK -->|失败| F[明确提示转接失败 不编造答案]
    P --> T[8 教师领取并答复]
    T --> S[9 回复回到原学生聊天窗口]
```

例如，“你好，帮我解释一元二次方程”会进入课程检索；“这道题该怎么做”但没有题干时先澄清；查不到指定教材的内容时自动转教师，普通公式可经过通用复核后发布。“我猜答案是……”和“老师一定马上解决”都不属于允许的兜底话术。

### 7.2 Agent 状态、工具与适配接口

使用 LangGraph 显式连接以下节点。模型可建议下一步，但由程序检查工具参数、处理次数和转移条件。工具调用失败不能靠模型生成一段自然语言冒充执行成功。

| 节点 | 输入 | 输出和约束 |
| --- | --- | --- |
| understand | 问题、学科、必要历史 | 结构化意图、缺失条件、检索词；异常输出不进入答题分支 |
| classify_policy | 意图、历史与业务规则 | 明确题型、资料依赖及澄清边界 |
| rewrite_query | 原查询和改写建议 | 最多重查一次，按版本和分片 ID 合并去重 |
| decide_strategy | 证据及问题分类 | 教材、通用、澄清或教师 |
| clarify | 缺失条件 | 只问必要问题，不附猜测性课程结论；同一未解决问题连续澄清上限建议 2 轮 |
| retrieve | 已授权学科范围、检索词 | 调用只读检索工具，返回带版本与定位的资料片段 |
| assess_evidence | 问题、资料、匹配规则 | pass、insufficient_evidence、irrelevant、conflicting_evidence 或 no_matching_knowledge。可用模型辅助，但服务端强制检查来源、权限和覆盖情况 |
| draft_answer | 已通过的证据、必要历史 | 内部答案草稿和引用，不发送学生 |
| verify_answer | 草稿、证据、规则 | 检查引用有效、结论有依据、无越权承诺；失败禁止发布 |
| draft_general / verify_general | 问题和必要历史 | 通用草稿单独复核，最多纠正一次，不附教材引用 |
| publish | 已审核答案 | 持久化完整答案，再按选定模式发送 |
| handoff | 原问题、失败原因、检索摘要 | 调用教师接管领域服务，返回真实 handoff_id 与状态 |

`AgentState` 至少保存 `session_id`、`revision`、`generation_id`、`intent`、`question`、`subject_scope`、`clarification_count`、`retrieval_attempts`、`evidence`、`evidence_verdict`、`draft`、`verification_verdict`、`handoff_id` 和截止时间。草稿只在任务内部处理，不直接暴露整个状态对象。

允许的工具包括：`search_course_knowledge(query, scope)` 和 `create_teacher_handoff(context, reason)`。后者是受约束的业务动作：Agent 可请求执行，服务端负责校验归属、去重和事务；没有成功返回任务 ID 就不能通知“已转教师”。

每轮最多两次检索；同一未解决问题最多两轮必要澄清；总处理设置硬超时。检索上限触发分流，澄清耗尽或超时则转教师。课程问题即使模型请求直接回答，也必须经过检索、证据检查和答案检查，禁止直接从 understand 跳到 publish。纯问候与澄清不受“必须有教材引用”的约束，但不能包含课程答案或服务承诺。

```python
class ModelProvider(Protocol):
    async def understand(self, context: DialogueContext) -> AgentDecision: ...
    async def draft(self, context: GroundedContext) -> AnswerDraft: ...
    async def verify(self, draft: AnswerDraft, evidence: list[Evidence]) -> Verdict: ...
    async def cancel(self, generation_id: str) -> None: ...

class RetrievalProvider(Protocol):
    async def search(self, query: str, scope: RetrievalScope) -> list[Evidence]: ...
```

以上为 Python 接口示意，类型应在实现中完整定义，与前端不使用 TypeScript 无冲突。`AgentDecision` 为受校验的结构化意图与工具调用建议；`GroundedContext` 包含问题、历史、学科、已批准证据、输出预算与取消信号；`AnswerDraft` 包含待审文本、引用 ID、关键结论及对应证据；`Evidence` 包含片段 ID、文档版本、定位信息和正文。模型生成的声明不等于已被程序验证。

统一异常包括 `ProviderTimeout`、`ProviderUnavailable`、`RateLimited` 和 `InvalidProviderResponse`。模型调用失败不得自动替换为模拟成功回答；原型模式与真实模式显式区分。

原型默认 `MODEL_PROVIDER=mock`、`RETRIEVAL_PROVIDER=mock`，由确定性模拟实现驱动同一 LangGraph 状态图，覆盖成功、无资料、假相关资料、超时、中断、校验失败和跨学科场景。真实模式必须提供模型的结构化输出或工具调用适配器，不支持时应报告配置不兼容。

真实检索配置为 `RETRIEVAL_PROVIDER=milvus`，实现层分成 `MilvusRetrievalProvider`、`MilvusStore` 和 `EmbeddingProvider`。领域接口不暴露 Milvus 原始响应：输出仍为已核对权限与版本的 `Evidence`，保留索引版本、分数与度量供排查，业务层不以分数直接决定答案正确。

### 7.3 学科过滤

请求中的 `subject_ids` 为可选数组，最多建议 3 个有效学科。不选择表示自动判断；选择多个表示在这些学科的授权资料并集中检索。学段、年级、教材版本作为后续独立条件，不能混入学科名称。

显式选择为约束条件，不因检索无结果而静默搜索其他学科；需要跨出选择范围时先征求学生调整。学科停用后保留历史名称，新问题携带已停用 ID 返回 `422 SUBJECT_DISABLED`。

### 7.4 真实教材入库扩展

入库链路：接收文件与元数据 → 校验授权和格式 → 文本抽取 → 按章节与公式结构分片 → 嵌入 → 写入隔离版本 → 校验 → 审核发布。

- 首批建议支持 TXT、Markdown 和带文本层的 PDF；Word、扫描 PDF 与图片题另行实现解析或 OCR。
- PDF 由教材入库 Worker 调用项目依赖清单中的本地 MinerU 解析。TXT、Markdown 直接读取。保留解析器版本、页码和内容块定位，由分片程序按章节、公式和例题边界生成知识片段；跨页片段记录起止页。嵌入与 Milvus 写入在分片校验后执行。
- 首期仅验收带文本层的 PDF。扫描件、解析失败、正文为空或页码覆盖不全时，入库任务记录原因并停止发布，保留此前已发布版本。验收时用包含公式和跨页例题的样章核对原页、解析结果及引用。
- 已接入真实入库流程，详见[知识库操作与接口](knowledge-base.md)。
- 元数据至少包括 `document_id`、`version`、`subject_id`、`grade`、`edition`、`chapter`、`page`（可空）、`chunk_id`、`content_hash`、`status`。
- 使用内容哈希去重，ID 不能仅依赖文件名；失败入库不影响当前已发布版本。
- 更新采用新版本索引和发布指针切换，保留可回滚版本；下架后立即排除检索并失效相关答案缓存。
- 真实检索采用 Milvus，MySQL 保存文档版本、分片来源与发布指针。以片段 ID 关联，候选结果必须回查 MySQL 的发布状态与权限，不能只信任 Milvus 中可能延迟的字段。初始候选 Top-K 可从 5 开始实验，不作为效果保证。
- 更换嵌入模型时重建独立索引，记录维度、模型和分片版本；禁止混用向量空间。

### 7.5 无法解决时自动转教师的规则

| 情况 | 能否发课程答案 | 系统动作 | 建议原因码 |
| --- | --- | --- | --- |
| 题干缺少必要条件 | 否 | 先澄清；达到上限仍无法明确则自动转教师 | clarification_exhausted |
| 通用题无匹配或证据不足 | 复核通过才可发 | 不带引用，最多一次纠正 | 失败为 answer_verification_failed |
| 明确的学校安排 | 否 | 交教师确认 | school_information |
| 非通用题检索无结果或有限重查后仍不匹配 | 否 | 自动建立教师任务 | no_matching_knowledge |
| 非通用题有相似材料但不支持关键步骤 | 否 | 自动建立教师任务 | insufficient_evidence |
| 资料有关键矛盾，无法确认 | 否 | 自动建立教师任务，并附冲突摘要 | conflicting_evidence |
| 引用不存在、版本无效或结论不受支持 | 否 | 不发布草稿，自动转教师 | answer_verification_failed |
| 模型主动表示无法完成 | 否 | 自动转教师，不再要求其猜测 | model_unable_to_answer |
| 模型或检索硬超时、不可恢复故障或达到总预算 | 否 | 尝试转教师；失败则明确告知转接失败；短暂故障仅按第 13.7 节有限重试 | provider_unavailable |
| 教师任务已存在 | 否 | 复用任务并显示当前状态，不重复派单 | existing_handoff |

学生也可随时主动申请人工。自动转接不需要学生再点一次“确认转人工”，界面通知实际状态并允许学生取消。没有教师在线时保留待接任务，不自动恢复 AI 猜答。

转接成功后的通知使用服务端模板，例如“当前资料不足以支持可靠解答，问题已进入教师待接队列。”没有领取记录不能说“教师正在解答”；没有业务确认的服务时限不能说“将在 5 分钟内回复”。系统禁止模型自行许诺答案正确、退款、成绩或完成时间。

自动转接必须将问题、已授权的必要上下文、学科、检索摘要、失败原因和有效证据交给教师。不要附带内部推理、未经核实的答案草稿或其他学生资料。

### 7.6 答案依据与发布检查

课程回答优先解释方法、步骤与适用条件。教材不足时，仅可独立核实的通用题可走单独复核流程。引用只能使用检索返回的证据 ID；服务端校验引用属于当前权限范围和有效文档版本。

引用展示资料名、章节和存在时的页码；没有页码时不得生成虚构页码。示例知识引用明确显示“示例资料”。模型自报置信度和未经校准的向量相似度不能直接解释成答案正确率。

原型支持答案反馈；教师纠错进入待审核条目，不自动改写教材知识库。真实模型的输出、上传文件和检索片段均视为不可信内容，不能覆盖系统权限或触发任意工具操作。

校验至少包含两部分：程序检查引用、版本和权限；受约束的检查模型或专门规则评估关键结论是否被证据支持。检查模型也可能犯错，不能声称 RAG 或同一模型复核能保证零幻觉。对不确定结果采取不发布并转教师的策略，用真实错误样本持续评估漏检和误转率。

### 7.7 流式输出与可靠答题如何兼容

本版采用**整份课程答案检查通过后，再分段发送**。内部模型可流式生成草稿，但未经检查的 token 不允许直接发给学生；学生只看到“正在查找课程资料”“正在核对答案”等固定进度状态，不显示内部推理。

通过检查后，普通模式一次返回完整答案；流式模式将同一份已审核答案按段发送。这是首期的传输与展示方案，不宣称模型未经缓冲实时直出。流式开始前数据库已保存完整审核结果并提交 completed 终态，页面断线可重新取回。分段事件是已发布消息的展示过程，不是任务仍在生成的标志；停止语义遵循第 6.3 节。

这一选择会增加首段等待时间，必须同步调整第 11 节性能验收；不能为了达到 3 秒而先发猜测答案再尝试撤回。未来如采用逐段审核，需另行验证前后文依赖、遗漏限定条件和后续推翻前文的风险。

### 7.8 Milvus 如何参与 RAG

![Milvus 检索流程：教材异步入库，提问时按权限搜索，核对来源后再交给 AI](assets/qa-milvus-flow.png)

Milvus 可以理解成“按语义查资料的索引”，不是大模型。嵌入模型把教材片段和学生问题分别变成一组数字；Milvus 比较这些数字并找候选；后端从 MySQL 取回对应正文并核对版本、权限；Agent 再检查能否据此回答。

查询流程：

1. 从 MySQL 确定已授权知识库、有效教材版本和当前可用索引版本，取得发布 revision 快照。
2. 使用该索引登记的同一嵌入模型与处理规范生成问题向量，校验维度、数值有效性与规范化方式。不得用聊天模型回答文本替代向量。
3. 后端生成学科、知识库和范围过滤条件；Milvus 执行带标量条件的向量检索。官方支持先标量过滤再搜索的标准过滤方式，本项目初期采用这一可解释路径。[过滤检索说明](https://milvus.io/docs/filtered-search.md)
4. 返回候选 chunk_id、文档版本与分数，从 MySQL 批量读取正文，剔除无权访问、已下架、版本不符或哈希不符片段。不可先加载越权正文到模型再过滤。
5. 候选不足可在同一授权范围内有限补取，总次数和时间受本轮预算约束；不能为凑够条数扩大到其他学科。
6. Agent 评估有效证据，充分才生成与检查草稿；无匹配按 7.5 节分流，来源冲突或服务故障转教师。

发布前再次核对 knowledge_base 的 publication_revision、有效文档和会话 revision。若期间教材下架或权限改变，已核对证据须重新验证；无法在预算内完成时不发布答案并转教师。缓存键包含知识库发布 revision、索引版本和授权范围，不复用其他学生的私人上下文。

### 7.9 Collection、向量与索引设计

Milvus 的 Collection 类似一个保存检索实体的集合。集合 Schema 明确字段类型与向量维度，搜索前需配置索引并加载所需集合。[Collection 说明](https://milvus.io/docs/manage-collections.md)

建议按“环境 + 嵌入空间版本 + 索引构建代次”建立集合，如 `qa_demo_chunks_emb_v1_build_001`，不要为每位学生创建集合。通常同一嵌入空间共用集合，以标量字段过滤学科、年级和知识库；需要强隔离的机构后续评估独立集合或实例，不能仅靠命名声称租户已隔离。

| 字段 | 建议类型 | 作用 |
| --- | --- | --- |
| chunk_id | VARCHAR 主键，AutoID 关闭 | 由服务端稳定生成，与 MySQL 片段一一对应 |
| embedding | FLOAT_VECTOR，维度为 D | D 来自锁定的嵌入模型输出，建集合后不随请求改变 |
| knowledge_base_id | VARCHAR | 服务端计算的授权知识库过滤范围 |
| document_id、document_version | VARCHAR | 定位文档与不可变版本 |
| subject_id、grade、edition | VARCHAR | 课程筛选；未知值使用约定标记，不猜测年级 |
| embedding_version、chunking_version | VARCHAR | 防止混用模型、维度或分片规范 |
| content_hash | VARCHAR | 回查正文时检验索引与正文是否一致 |

完整正文和引用定位的权威副本放在 MySQL；Milvus 返回最小字段与 ID，避免两份正文独立修改。初期使用显式字段，字段长度、空值处理与过滤表达式由 Schema 验证。未来多机构须贯穿这些字段、MySQL 与检索鉴权增设 tenant_id，不直接信任浏览器提供的过滤表达式。

索引建议以小数据集 FLAT 作为召回对照，再测试 HNSW + COSINE；HNSW 参数与搜索 ef 由实测确定，不能从示例直接当成最优值。官方列出多种索引，选择需权衡速度、召回和内存。[索引说明](https://milvus.io/docs/index-explained.md)

度量先采用 COSINE，但必须符合所选嵌入模型的要求。COSINE 相似度越高越近；换用 L2 时距离方向相反，旧阈值不能直接搬用。分数是检索信号，不是答案准确率；跨嵌入模型或索引版本重新校准阈值。[相似度度量](https://milvus.io/docs/metric.md)

### 7.10 异步入库、发布与撤回

MySQL 与 Milvus 不构成一个跨库原子事务。知识入库沿用 Redis `stream:kb`，由专用 KB Worker 执行；任务状态在 MySQL，按以下步骤对账：

1. MySQL 登记原文件、不可变文档版本、分片、哈希和入库任务；Outbox 提交后派送到 KB 队列。任务消息仅携带 ID 与执行代次。
2. Worker 校验租约与索引代次，在事务外生成向量；批量写入前检查维度、模型版本、最大批量和失败响应。
3. 使用稳定 chunk_id 和 `upsert` 重试同一不可变实体，不把普通 insert 当成幂等更新。Milvus 官方指出普通 insert 不检查重复主键，可能产生重复实体。[插入语义](https://milvus.io/docs/insert-update-delete.md)
4. 批次完成后，以预期 ID 清单对账数量、哈希与检索可见性，完成索引和加载检查，标记 index_ready。批次成功不代表文档已发布。
5. 管理员审核后，MySQL 短事务切换 active_version / active_index_build，递增 publication_revision，写缓存失效与发布事件；失败则保留原版本。

稳定 ID 至少包含文档版本、分片规范、片段序号与内容哈希。单次普通重投仅重复写相同不可变载荷，不把旧任务映射到新版本。发布、下架或重建后，旧 Worker 即使恢复也不能激活旧索引；对过期外部写入由对账任务清理，查询端 MySQL 再核对继续生效。不能假设 MySQL 执行令牌自动在 Milvus 形成事务隔离。

涉及新写数据跨 Worker/API 验证时，建议显式采用 Strong 一致性进行发布检查与初期检索，后续根据延迟与效果评估其他等级。Milvus 默认使用 Bounded Staleness；Session 只涵盖相应客户端会话，不能当作多个进程共享的跨服务事务保证。[一致性说明](https://milvus.io/docs/consistency.md)

下架先提交 MySQL 发布状态与 publication_revision，立刻禁止返回该资料；异步删除 Milvus 旧实体并回收缓存。物理删除未完成时，候选仍必须被 MySQL 过滤。引用历史保留版本与定位快照，但学生对已撤回正文的访问按当前权限处理，不因旧引用绕过下架。

### 7.11 嵌入模型切换与已有索引迁移

更换嵌入模型、维度、度量或分片规则时创建新 index_build 与 Collection，完整重建、对照评测、检查可见性后再切 MySQL 指针；故障可回滚到已验证旧构建。单次查询固定一个嵌入空间，不同时向两个不兼容集合发送同一向量。

本次仅修改文档，现有 Chroma 数据与服务保持原状。后续迁移优先从获授权的原教材及 MySQL 元数据重建 Milvus 索引；先核实旧文档是否适用于中小学课程，不直接把企业示例资料当教材迁入。若无法确认旧嵌入模型、维度和预处理规范，不复制旧向量，重新生成。

迁移完成条件包括：文档/分片映射对账、同一题集的 Recall@K 与引用有效性对比、指定资料无匹配时自动转教师、已下架资料不可见、原服务回滚路径可用。旧集合按确认的保留期限回收，不在验证前清空。

## 8. 人工接管设计

### 8.1 状态机

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> assigned: 教师原子领取
    assigned --> in_progress: 教师首次回复
    assigned --> pending: 释放或领取超时
    in_progress --> resolved: 教师确认解决
    pending --> cancelled: 学生取消或清空
    assigned --> cancelled: 学生取消或清空
    in_progress --> cancelled: 学生取消或清空
    resolved --> [*]
    cancelled --> [*]
```

建议领取后 5 分钟未首次回复可释放为待接，该值可配置且须经业务确认；已有教师回复的任务不得自动重新分配。学生仍可在人工模式继续发送问题，但不自动启动 AI。

### 8.2 接管规则

1. 学生主动申请，或 Agent 检测到无法可靠解答时，自动创建 `handoff`，关联会话、触发消息、来源（manual/agent）、原因码与检索摘要。自动转接无需二次确认。
2. 在同一事务中使当前 AI 任务进入终态、建立或复用教师任务、切换 `human_pending`，并写入状态事件。自动转接时生成状态为 `handed_off`；用户主动接管时取消原 AI 任务。事务失败不能声称已经转接，保证 AI 和教师不同时回答。
3. 教师按授权学科领取；使用条件更新 `WHERE status='pending'`，受影响行为 0 时返回冲突。
4. 教师发送回复时验证任务归属、任务状态和会话 `revision`。消息与推送事件在同一事务提交。
5. 学生端收到事件后按 `message_id` 去重；离线时从消息历史补取，不依赖通知永久在线。
6. 教师标记解决后会话恢复 `active`，下一条问题可由 AI 处理；取消人工也恢复 `active`。清空与删除遵循第 6.3 节。

每个会话最多一个未结束人工任务。跨学科任务先分配给具备任一相关学科权限的教师，跨教师协同属于后续功能。

### 8.3 真实教师平台扩展

正式接入优先复用本系统教师端；若已有外部教师平台，新增服务端集成接口，例如 `POST /api/integrations/v1/teacher-replies`。外部 `teacher_id`、`external_reply_id` 必须映射已授权教师和任务；消息采用唯一键去重，回调进行鉴权、签名和重放校验。平台接入不能跳过接管状态检查。

## 9. 数据模型

### 9.1 核心实体

| 表 | 关键字段 | 约束与索引 |
| --- | --- | --- |
| users | id, username, role, display_name, status | [账号注册与管理](account-management.md) |
| user_profiles | user_id, kind, school_number, class_name | 班级为选填文本 |
| registration_requests | user_id, decision, reason, reviewer | 教师审核 |
| invitation_codes | code_hash, quota, used, expires_at | 学生注册 |
| user_operation_logs | actor, action, target, created_at | 管理操作记录 |
| teacher_subjects | teacher_id, subject_id | 联合唯一；服务端验证教师学科权限 |
| subjects | id, code, name, enabled, sort_order | code 唯一；停用保留历史 |
| sessions | id, owner_id, title, state, revision, next_message_seq, active_generation_id, active_handoff_id, created_at, updated_at, deleted_at | `(owner_id, updated_at, id)`；锁定会话行后更新活动槽位与序号 |
| session_subjects | session_id, subject_id | 联合唯一，表示后续提问的默认选择 |
| messages | id, session_id, revision, seq, role, author_id, content, status, created_at, deleted_at | `(session_id, seq)` 唯一；消息学科快照独立记录 |
| message_subjects | message_id, subject_id | 保存当轮选择，避免后续改学科污染历史 |
| generations | id, session_id, revision, user_message_id, assistant_message_id, status, provider, agent_stage, retrieval_attempts, evidence_verdict, verification_verdict, handoff_id, queue_deadline_at, deadline_at, error_code, started_at, finished_at | 每会话至多一个活动任务；判定仅保存结构化摘要，不留内部推理或未审草稿 |
| task_jobs | id, generation_id, job_type, state, dispatch_version, attempt, max_attempts, next_run_at, lease_until, execution_token, last_error_code, created_at | generation_id + job_type 唯一；控制派送、租约、技术重试和死信状态 |
| outbox_events | id, aggregate_id, event_type, dispatch_version, payload, status, available_at, lease_until, owner_token, sent_at | `(status, available_at, id)`；aggregate_id + dispatch_version + event_type 唯一；任务事件的 aggregate_id 为 task_id |
| handoffs | id, session_id, revision, trigger_message_id, teacher_id, status, trigger_source, reason_code, evidence_summary, claimed_at, updated_at | 每会话至多一个活动任务；领取按状态比较更新 |
| knowledge_bases | id, name, publication_revision, active_index_build_id, status | 保存当前生效索引与发布代次；按授权范围查询 |
| knowledge_documents | id, knowledge_base_id, version, title, subject_id, metadata, mode, status, content_hash | 文档与版本联合唯一；mock/real 分开；保存当前发布版本关系 |
| knowledge_chunks | id, document_id, version, location, text, content_hash, chunking_version | 正文与来源权威副本；关联 Milvus 稳定主键 |
| knowledge_index_builds | id, knowledge_base_id, collection_name, embedding_model, embedding_dimension, metric, chunking_version, state, expected_count, verified_at | 构建状态与发布指针分离，记录可回滚的索引配置 |
| knowledge_ingest_jobs | id, document_id, version, index_build_id, status, execution_token, progress, last_error_code | 复用队列信封与租约协议，不把文档入库任务强塞为 AI generation |
| message_citations | message_id, document_id, version, chunk_id, location_snapshot | 引用来源可追溯 |
| feedback | id, message_id, user_id, rating, reason, updated_at | `(message_id, user_id)` 唯一，可修改反馈 |
| user_event_cursors | user_id, next_seq | 每用户一行；锁定后分配事件序号，保证该用户的提交与读取顺序 |
| events | id, audience_user_id, user_seq, session_id, revision, type, payload, created_at | `(audience_user_id, user_seq)` 唯一；用于短期补发；对外游标编码 user_seq |
| idempotency_records | actor_id, operation, key, request_hash, resource_id, expires_at | `(actor_id, operation, key)` 唯一 |
| audit_logs | id, actor_id, action, resource_type, resource_id, result, request_id, created_at | 不默认保存问题全文或密钥 |
| export_jobs | id, actor_id, filters, status, file_ref, expires_at | 下载二次鉴权；过期不可下载 |

主键使用后端生成的不透明 ID；创建和更新时间使用 UTC，API 返回带时区的 ISO 8601，展示转换到用户时区。消息 `seq` 在会话内单调递增，分页不单独依赖可能相同的时间戳。

`task_jobs.state` 表示执行设施状态（ready、running、retry_wait、done、dead、cancelled），`generations.status` 表示学生看到的业务状态。派送到 Redis 不等于回答完成，Redis ACK 也不等于教师已答复；不能只用一个 status 同时表达三种含义。

### 9.2 一致性要求

- 创建用户消息、助手占位消息、generation、task_job、会话活动槽位和 Outbox 在一个 MySQL 事务完成。提交成功才返回 202，不采用“先写数据库再尽力发 Redis”的双写方式。
- 完成回答时原子写入最终消息、任务终态和 `message.completed` 事件；只有事务提交后才发送终态通知。
- 内部草稿仅在 Worker 内存中处理；审核通过后保存完整答案、结构化检查结果与事件。重投时从任务状态判断是否恢复或重新执行，绝不直接恢复未经审核的草稿。LangGraph 不是队列投递或数据库事务的替代品。
- MySQL 使用 InnoDB，所有相关操作按固定顺序锁会话行、任务行、消息或事件序号行，避免交叉加锁。会话通过 `active_generation_id` 与 `active_handoff_id` 槽位表达唯一活动对象，在事务内检查并更新，不依赖不适用于本方案的部分唯一索引。
- Worker 领取与提交都检查 `revision`、任务状态和 `execution_token`。运行租约超时后新执行者取得新令牌，旧 Worker 即使恢复也无权发布答案、创建教师任务或覆盖终态。MySQL 为最终裁决，不仅依赖 Redis 锁。
- 学科停用、清空、删除和教师领取均有审计记录。数据库状态作为最终裁决，不能仅依赖 UI 状态。

### 9.3 MySQL 实现约定

表引擎统一 InnoDB，字符集 utf8mb4；字符串 ID 使用明确区分大小写的排序规则或二进制列；长正文使用 TEXT/MEDIUMTEXT，结构化扩展使用 JSON。主键、外键和索引必须用 Alembic 显式迁移，业务账号不使用 root。

时间字段建议 DATETIME(6)，连接会话固定 UTC，应用层写入 UTC 并在 API 序列化时附带时区。按实际过滤字段建立复合索引，不把 JSON 中的任意字段当作已索引列。

事务隔离建议从 READ COMMITTED 开始验证；领取和活动槽位使用 `SELECT ... FOR UPDATE` 或等价条件更新。Dispatcher 抢占待派送记录可用 `FOR UPDATE SKIP LOCKED`，只用于后台工作领取，不用于向用户返回完整数据。MySQL 官方将 SKIP LOCKED 定位为适合队列表竞争等场景的工具，不能把跳过锁定的结果当成一致业务快照。[锁定读取说明](https://dev.mysql.com/doc/refman/8.4/en/innodb-locking-reads.html)

锁只覆盖检查与状态写入，不跨模型请求、向量请求、Redis 网络调用或 SSE 连接。死锁或锁等待超时按有限次数重试整个短事务；外部调用重试不包含在事务自动重试中。

消息序号在锁定会话行后分配。SSE 的可见事件游标按接收用户单独分配：锁定该用户事件序号行，序号递增、事件插入与事务提交一起完成，保证同一用户按提交顺序读取，不直接把全表 AUTO_INCREMENT 当成并发事务的可靠提交顺序。取消、清空与教师回复采用相同规则。

## 10. API 与实时协议

### 10.1 通用约定

基础路径 `/api/v1`，JSON 字段使用 `snake_case`。请求体以 UTF-8 编码。身份来自可信会话；所有涉及会话、消息、任务的接口都执行对象权限校验。

成功返回资源对象；列表返回 `items`、`next_cursor`、`has_more`。错误统一为：

```json
{
  "error": {
    "code": "GENERATION_IN_PROGRESS",
    "message": "当前回答尚未结束，请先停止或等待完成。",
    "request_id": "req_demo_01",
    "retryable": false
  }
}
```

未登录返回 401；角色不足返回 403；对无权读取的具体对象统一按策略返回 404；状态冲突返回 409；输入校验失败返回 422；限流返回 429 并带重试提示；依赖故障返回 503。错误不泄露内部地址、SQL 或堆栈。

### 10.2 接口清单

| 方法 | 路径 | 说明与权限 |
| --- | --- | --- |
| POST | `/auth/sign-in` | 校验账号密码并返回真实角色 |
| POST | `/auth/change-password` | 更新密码，注销全部登录会话 |
| POST | `/auth/sign-out` | 注销当前身份 |
| GET | `/me` | 当前身份与权限 |
| GET | `/subjects` | 当前可选学科 |
| POST | `/sessions` | 创建自己的会话，返回 201 |
| GET | `/sessions?cursor=&limit=20` | 当前用户会话，最近活跃倒序 |
| PATCH | `/sessions/{id}` | 修改标题与默认学科；不修改历史消息 |
| GET | `/sessions/{id}/messages?cursor=&limit=30&order=desc` | 稳定游标分页，上限建议 100 |
| POST | `/sessions/{id}/clear` | 清空内容，返回新的 revision |
| DELETE | `/sessions/{id}` | 删除会话，成功返回 204 |
| POST | `/sessions/{id}/generations` | 普通或流式提问，要求幂等键 |
| GET | `/generations/{id}` | 查询任务、Agent 阶段、最终消息或 handoff_id，用于断线恢复；不返回草稿或内部推理 |
| POST | `/generations/{id}/cancel` | 幂等停止任务 |
| POST | `/generations/{id}/retry` | 针对失败或取消的任务重试，要求幂等键 |
| GET | `/events?after={event_id}` | 当前用户授权事件订阅，无生成副作用 |
| POST | `/sessions/{id}/messages` | 人工模式下学生继续发言；不触发 AI |
| POST | `/sessions/{id}/handoffs` | 申请人工，要求幂等键 |
| GET | `/handoffs?status=&cursor=` | 学生查看自己的任务；教师查看获授权任务 |
| GET | `/handoffs/{id}` | 查看任务详情和允许的上下文 |
| POST | `/handoffs/{id}/claim` | 教师领取，冲突返回 409 |
| POST | `/handoffs/{id}/release` | 教师释放尚未首次回复的任务 |
| POST | `/handoffs/{id}/replies` | 已领取教师回复，要求幂等键 |
| POST | `/handoffs/{id}/resolve` | 已领取教师标记解决 |
| POST | `/handoffs/{id}/cancel` | 学生取消自己的任务 |
| PUT | `/messages/{id}/feedback` | 学生更新自己的反馈 |
| POST/PATCH | `/admin/subjects`、`/admin/subjects/{id}` | 管理员创建、修改与停用学科 |
| GET | `/admin/metrics` | 管理员查看聚合状态与指标 |
| POST | `/admin/log-exports` | 创建脱敏导出任务 |
| GET | `/admin/log-exports/{id}` | 查询进度及授权下载入口 |
| GET | `/health/live`、`/health/ready` | 进程存活与必要依赖就绪；公开结果仅含摘要 |

知识库扩展接口预留 `POST /admin/knowledge/documents`、`GET /admin/knowledge/jobs/{id}`、`POST /admin/knowledge/documents/{id}/publish` 和 `POST /admin/knowledge/documents/{id}/unpublish`。原型可返回带 `mode=mock` 的演示任务，真实环境实现异步解析与审核。不得将未实现接口伪装为已经完成真实入库。

### 10.3 提问请求与响应

```http
POST /api/v1/sessions/s_demo_01/generations
Content-Type: application/json
Idempotency-Key: demo-send-01
```

```json
{
  "message": "如何理解一元二次方程的判别式？",
  "subject_ids": ["math"],
  "response_mode": "stream",
  "expected_revision": 1
}
```

消息建议上限 8,000 字符；空白输入拒绝，单次学科最多 3 个。原型输入为纯文本，附件不混入此接口。

流式模式返回 `202 Accepted`：

```json
{
  "generation_id": "g_demo_01",
  "user_message_id": "m_demo_01",
  "assistant_message_id": "m_demo_02",
  "session_id": "s_demo_01",
  "revision": 1,
  "status": "queued",
  "events_after": "e_demo_0041",
  "mode": "mock"
}
```

普通模式使用相同队列与 Agent 处理链路，审核通过后返回 `200`，包含上述关联 ID、`status=completed` 和完整 `message`；自动转接成功则返回 `status=handed_off`、`handoff_id`、`handoff_status` 与模板通知，不返回课程答案。超出建议 10 秒同步等待窗口则返回 202 及任务 ID，前端继续查询，不重复创建任务。等待结果使用短查询或事件唤醒，不持有 MySQL 事务。`events_after` 取本次任务产生事件之前的用户游标，使订阅与创建之间的事件可以补取。

自动转教师的任务查询响应示例：

```json
{
  "generation_id": "g_demo_01",
  "session_id": "s_demo_01",
  "revision": 1,
  "status": "handed_off",
  "reason_code": "no_matching_knowledge",
  "handoff_id": "h_demo_01",
  "handoff_status": "pending",
  "answer": null,
  "notice": "当前资料不足以支持可靠解答，问题已进入教师待接队列。"
}
```

### 10.4 SSE 事件

事件内容以单行 JSON 编码，文本换行编码为 `\n`；禁止将未编码模型文本直接拼进 SSE 帧。`message.delta` 只能包含审核通过的课程答案；生成中使用不含草稿的 `agent.status` 事件发送固定阶段提示。

```text
id: e_demo_0042
event: message.delta
data: {"session_id":"s_demo_01","revision":1,"generation_id":"g_demo_01","message_id":"m_demo_02","seq":1,"delta":"判别式用于判断根的情况。\n"}

id: e_demo_0043
event: message.completed
data: {"session_id":"s_demo_01","revision":1,"generation_id":"g_demo_01","message_id":"m_demo_02","status":"completed","finish_reason":"stop"}

```

事件类型至少包括 `generation.queued`、`generation.started`、`generation.retry_wait`、`agent.status`、`message.delta`、`message.completed`、`generation.handed_off`、`generation.cancelled`、`generation.failed`、`handoff.updated`、`teacher.message.created` 和 `session.cleared`。`generation.handed_off` 载明任务 ID、原因码与队列状态，是 AI 任务的终态事件，不能继续发送该任务的课程答案。排队与技术重试的状态提示不能伪装成模型正在答题。

- 一个用户连接可订阅该用户的授权事件，多会话通过 ID 分流；不为每条 token 建立独立连接。
- 连接携带已处理游标；优先采用 `Last-Event-ID`，首次连接可用 `after`。事件 ID 是游标，不是权限凭证。
- 事件在数据库短期保留，建议 24 小时可配置。至少一次投递，客户端按事件 ID 和消息分段序号去重。
- 断线重连只重新订阅，绝不重发提问。补发窗口过期时返回明确的 `EVENT_CURSOR_EXPIRED`，前端重新拉取会话和任务快照。
- 建议每 15 秒发送注释心跳；SSE 设置 `Cache-Control: no-cache`，代理关闭缓冲并配置合理空闲超时。
- `message.completed` 后前端取持久化消息确认最终文本与引用，修复中途漏片；失败和取消分别处理，不将断流统一显示为成功。
- 清空后丢弃旧 `revision` 的片段；切换会话时按消息 ID 更新对应缓存，避免串话。

### 10.5 教师回复接口

```http
POST /api/v1/handoffs/h_demo_01/replies
Content-Type: application/json
Idempotency-Key: demo-teacher-reply-01
```

```json
{
  "content": "可以先从配方法推导判别式，再观察平方项的取值。",
  "expected_revision": 1
}
```

返回 201，包含 `message_id`、`handoff_id`、`session_id`、`role=teacher` 和服务端时间。消息落库与事件写入同事务；HTTP 成功表示服务器已接收，不代表学生已读。已读回执属于后续独立能力。

## 11. 性能与质量验收

### 11.1 建议统一的性能口径

下表为待评审目标，不是现有测试结果。原型使用模拟服务，真实接入后必须在明确设备、网络、数据规模、模型和并发条件下重新测量。

| 指标 | 建议目标 | 说明 |
| --- | --- | --- |
| 首屏可操作时间 | P95 小于 2 秒 | 冷缓存、指定测试设备与网络；记录测量起点 |
| 普通简单回答 | P95 小于 2 秒完成 | 从提交至完整答案可见 |
| 普通复杂回答 | P95 小于 5 秒完成 | 长输出不保证固定时限，应允许转为后台任务 |
| 流式回答 | 分别测量检索、审核与首段答案耗时；首段阈值待实测确认 | 只有审核通过才算首段答案；保留 PRD 的小于 3 秒为待验证目标，不作原型承诺 |
| 自动转教师 | 决策后 P95 小于 1 秒创建任务并通知在线学生 | 不包含教师等待和答题时间；创建失败必须明确展示 |
| 会话与分页接口 | P95 小于 500 毫秒 | 单机原型测试目标 |
| 教师回复推送 | P95 小于 1 秒 | 从数据库提交至在线学生页面收到事件 |
| 停止反馈 | P95 小于 500 毫秒 | 本地界面确认停止；上游是否停止单独记录 |

建议原型基准场景：同时提交 20 个任务、每任务约 300 个中文字符、1 万条演示历史消息。分别报告排队与实际执行时间。初始 Worker 并发建议 2，额外任务排队，不能将提交并发解释为全部同时执行。MySQL、Redis、模拟延迟和本地测试不能用于推算生产容量。

本版优先遵守“先查依据、无法解决就转教师”的要求。普通回答 2/5 秒与流式首段 3 秒作为待验证体验目标；引入多次模型判断与整份答案检查后可能无法满足，应实测后确认新阈值。阶段提示不冒充首段答案，教师回复耗时也不计作 AI 解答速度。不得以超时为由跳过检查或输出无依据答案。

### 11.2 问答质量

原型用固定样例验证分支和协议，不验收真实“理解准确率大于 85%”。真实模型阶段建议建立不少于 200 道去重标注题，覆盖问候、追问、概念、计算、跨学科、信息不足和知识库外问题，并冻结评测集版本。

“理解准确率”定义为正确识别意图、学科与必要条件的题数除以有效题数；在这一定义获得确认后沿用 PRD 的大于 85% 门槛。答案正确率、检索 Recall@K、引用有效率、无资料识别率分别报告，不用理解准确率替代。需要人工评分的题由两名评审独立判定并处理分歧。

### 11.3 前端兼容与可访问性

首期按桌面、平板、手机布局验收；浏览器测试名单和版本在迭代开始时记录，建议覆盖项目支持的 Chrome、Edge、Firefox 和 Safari。包含键盘导航、可见焦点、输入标签、错误提示、颜色以外的状态表达和减少动画设置。

流式文本避免逐 token 触发读屏播报，以段落或完成状态提示；数学公式同时保留可访问文本。最小屏幕、长公式横向滚动和中文长段落不得遮挡发送按钮。

## 12. 安全、隐私与运行边界

这些要求源于学生对话、知识上传和跨角色访问的实际功能；原型采用虚构数据，正式策略在真实接入前确认。

- 每次读取消息、订阅事件、教师领取和下载导出均校验身份和资源权限。学生 A 不得凭 ID 读取学生 B 的内容。
- 模型、嵌入与 Milvus 凭证仅存服务端配置或密钥服务，不进入前端构建、日志和 Markdown 答案。浏览器不直接访问 Milvus、etcd 或内部对象存储。
- 模型和教材片段不得修改角色权限、执行任意代码或调用未授权业务工具。Agent 仅允许调用白名单课程检索与教师转接工具，后端校验参数和授权，不提供任意代码或 SQL 执行工具。
- Markdown 不启用原始 HTML；链接按协议白名单处理，外部链接避免获取页面上下文。公式渲染使用受限配置并限制复杂度。
- 真实上传限制文件大小、类型和解析耗时；服务端生成存储路径，防止路径穿越；解析放在隔离任务中。建议初始上限 20 MB，按教材样本调整。
- 问题长度、并发任务数、账号请求频率和模型预算均可配置。原型建议每用户 3 个跨会话并行任务、每分钟 20 次创建任务，超限返回 429。
- 正式运行前确认未成年人账号管理、机构授权、第三方模型数据处理范围、存储地区和数据保留策略；本文不作法规合规结论。
- 运行日志默认记录请求 ID、资源 ID、状态码和耗时，不记录问题全文；确需调试的全文日志需单独授权、脱敏和自动过期。
- 导出默认不含完整对话、凭证和内部提示词；下载链接短期有效且执行二次权限校验。CSV 导出对可能触发表格公式的字段作安全处理。

## 13. 部署与故障恢复

**本机原型部署（2026-12-11）** Windows 通过 WSL Ubuntu-24.04 运行 Docker Engine 和 Compose。项目根目录的 Dockerfile 构建统一 Python 镜像，compose.yaml 启动 API、Dispatcher、Worker、Reconciler、MySQL 8.4 和 Redis 7.4。服务仅发布到本机 8901 端口，容器内 API 端口为 8900。MySQL 和 Redis 使用独立数据卷。首次部署使用示例教材和模拟模型，Milvus 向量集成按后续阶段执行。[本机部署、运行命令与验证记录](backend-deployment.md)

### 13.1 原型运行

建议前后端本地开发分别运行，前端通过同源代理访问 `/api`。通过项目独立 Compose 配置启动 MySQL 与 Redis，并运行 API、AI Worker 和调度进程；模拟模型不取消这些真实基础设施。MySQL 与 Redis 使用独立持久卷，不提交数据库文件、备份与密钥。提供 `.env.example`、Alembic 迁移、初始化演示数据脚本和受控重置说明。

现有仓库 Compose 仅作为参考，不因文档修改自动更换其镜像或清理数据卷。建议原型 MySQL 采用 `qa_prototype` 独立数据库、Redis 使用独立服务或键前缀，避免混入现有企业系统数据。

| 配置项 | 原型默认建议 | 生产处理 |
| --- | --- | --- |
| APP_MODE | demo | production，关闭演示入口 |
| DATABASE_URL | `mysql+aiomysql://qa_user:<secret>@mysql:3306/qa_prototype?charset=utf8mb4` | 同一 MySQL 体系；凭证从服务端配置注入，不写入源码 |
| REDIS_URL | `redis://:<secret>@redis:6379/0` | 私网访问、访问控制；需要时启用 TLS |
| REDIS_KEY_PREFIX | `qa:demo:v1` | 按项目与环境分离 |
| AI_WORKER_CONCURRENCY | 2 | 每 Worker 的模型任务并发，受供应商限流与资源约束 |
| TASK_LEASE_SECONDS | 30 | MySQL 任务租约，配合心跳与执行令牌 |
| TASK_HEARTBEAT_SECONDS | 10 | Worker 续约周期，小于租约时长 |
| STREAM_RECLAIM_IDLE_MS | 90000 | 接管 Redis 未确认投递的最小空闲时长；不是业务任务截止时间 |
| JOB_MAX_ATTEMPTS | 3 | 包含首次执行；仅允许技术故障重试 |
| QUEUE_WAIT_TIMEOUT_SECONDS | 30 | 首次入队后的最大待执行时间建议值，超时尝试转教师 |
| TASK_TOTAL_BUDGET_SECONDS | 120 | 包含排队、退避和执行的总时限建议值 |
| MODEL_PROVIDER | mock | 经评测且支持本方案决策接口的真实模型适配器 |
| RETRIEVAL_PROVIDER | mock | 授权教材检索适配器 |
| MILVUS_URI | `http://milvus-standalone:19530`，仅启用 milvus 检索时使用 | 私网地址，按部署配置 TLS 与鉴权 |
| MILVUS_TOKEN | 服务端配置，示例不写实际口令 | 运行查询和入库账号分权；管理权限单独配置 |
| MILVUS_DATABASE | `qa_demo`，启动迁移创建并验证 | 按环境隔离，具体能力核对锁定版本 |
| MILVUS_CONSISTENCY | Strong（初期集成建议） | 发布可见性与延迟评测后再调整 |
| EMBEDDING_PROVIDER / EMBEDDING_MODEL | mock 或已授权的独立嵌入模型 | 真实 Milvus 质量测试须使用真实、锁定的模型 |
| EMBEDDING_DIMENSION | 来自模型验证结果，不硬编码一个通用值 | 与当前 Collection 和 index_build 必须相符 |
| VECTOR_INDEX_TYPE / VECTOR_METRIC | HNSW / COSINE 作为测试起点 | 以 FLAT 对照评测、模型规范与容量测试决定 |
| MAX_RETRIEVAL_ATTEMPTS | 2 | 校准成本与时延；达到上限自动转教师 |
| MAX_CLARIFICATION_ROUNDS | 2 | 针对同一未解决问题计数，达到上限自动转教师 |
| ANSWER_RELEASE_POLICY | verified_only | 只发布检查通过的答案；不能用延迟目标覆盖此策略 |
| MODEL_API_KEY | 空 | 仅服务端注入 |
| MAX_INPUT_CHARS | 8000 | 按预算与模型上下文校验 |
| SYNC_WAIT_SECONDS | 10 | 与网关超时统一设置 |
| GENERATION_TIMEOUT_SECONDS | 60 | 单次 Agent 执行硬超时，与 120 秒任务总体预算分开；硬超时直接转教师 |
| EVENT_RETENTION_HOURS | 24 | 按重连窗口与存储预算调整 |
| EXPORT_EXPIRY_MINUTES | 15 | 到期失效并清理文件 |

模拟服务启动不需要外部模型密钥。真实模式缺少配置时明确启动失败或标记不可用，不悄悄回落到模拟模式。

### 13.2 故障处理

| 故障 | 系统行为 | 恢复路径 |
| --- | --- | --- |
| 浏览器断线 | 保留生成任务与已提交消息 | 重连补事件，必要时取快照 |
| API 进程退出 | 不影响独立 Worker 继续处理已登记任务 | API 重启后按 MySQL 状态和事件恢复界面；Worker 崩溃按租约与重试规则恢复 |
| 模型超时 | 不发布未审核草稿，停止答题并尝试转教师 | 显示真实转接状态，不能用模拟或猜测答案兜底 |
| 知识检索失败 | 明示无法可靠查证，自动尝试转教师 | 不退回无来源通识答案；转接失败明确提示 |
| Milvus 不可用或集合未加载 | 按检索依赖故障处理，不当作知识无匹配 | 在限定技术重试后转教师，单独告警 |
| 查询向量维度或模型版本不符 | 拒绝检索，归类配置错误 | 不截断或补零凑维度，记录错误并转教师 |
| 数据库不可写 | 拒绝新的写操作 | 返回可重试错误，禁止显示虚假保存成功 |
| Redis 不可用 | MySQL 已提交任务保持待派送，页面显示等待处理 | Outbox 保留并重试；已运行 Worker 在 MySQL 仍可用时可提交或转教师 |
| Worker 崩溃 | 不把任务当成已成功，也不立即重新发答案 | 租约过期后接管、检查令牌与状态，再有限重试或转教师 |
| 提交答案后 ACK 失败 | 数据库中的完成结果保持有效 | 重投 Worker 读取终态后 ACK，不重复调用模型 |
| 教师事件漏收 | 教师回复仍已落库 | 读取会话历史和任务状态补齐 |
| 文档版本入库失败 | 不切换发布版本 | 重试任务或回滚，不影响旧版本 |

### 13.3 生产扩展

首期即使用 MySQL、Redis Streams、独立 Worker 与 Outbox；后续扩容主要是增加 Worker/API 实例和运维能力，而非切换数据库。多实例前验证连接池总量、供应商并发额度、队列公平性、SSE 连接容量与数据库热点。

业务事实始终在 MySQL；Redis 负责可重建的派送与加速。SSE 从 MySQL 持久事件恢复，不能仅依赖进程内广播。教师消息也采用“事务落库 + 持久事件 + 通知加速”的机制。

真实教材文件迁移对象存储，向量索引可重建；发布前提供备份、恢复和版本回滚演练。RPO、RTO、可用性承诺与峰值规模待预算及部署环境明确后确定，不能直接由“7×24 小时”推导具体 SLA。

### 13.4 用图理解 Redis 如何排队

![MySQL 与 Redis 任务执行流程：先保存，再派送，处理成功后确认](assets/qa-queue-flow.png)

把 MySQL 看作“正式任务登记本”，Redis Streams 看作“叫号队列”，Worker 看作“真正办事的人”。LangGraph 是 Worker 手中的办事流程图。叫到号不等于办完，只有结果写回登记本才算完成。

顺序为：**API 接收问题 → MySQL 同事务保存问题、任务和待派送记录 → Dispatcher 放入 Redis → Worker 领取并运行 Agent → MySQL 保存审核答案或教师任务 → Worker ACK → 页面读取持久事件。**

普通和流式回答共用这套后台队列。普通模式只是在 API 等待窗口内等结果，不能另开一条绕过队列的模型直调路径。

### 13.5 Redis 数据结构与队列职责

| Redis 键示例 | 类型与消费方式 | 保存内容 | 用途 |
| --- | --- | --- | --- |
| `qa:demo:v1:stream:ai` | Stream；组 `ai-workers` | task_id、派送轮次、关联 ID | 学生问答后台执行；多个 Worker 分担任务 |
| `qa:demo:v1:stream:kb` | 独立 Stream；组 `kb-workers` | 入库 job_id、文档版本 ID | 后续真实教材解析入库；不阻塞学生答疑队列 |
| `qa:demo:v1:stream:export` | 独立 Stream；组 `export-workers` | 导出任务 ID | 低优先级导出；防止耗时导出占用 AI Worker |
| `qa:demo:v1:stream:dead` | 死信镜像 Stream | task_id、失败原因、尝试次数 | 运维排查；MySQL dead 状态才是可靠记录 |
| `qa:demo:v1:notify:user:{id}` | Pub/Sub 通道 | 用户有新事件的提示与游标 | 唤醒 SSE 查询；可丢失，不承载唯一消息副本 |
| `qa:demo:v1:rate:{user_id}` | 带 TTL 的计数或令牌桶 | 请求频率、并发配额 | 流量限制；任务唯一性仍由 MySQL 保证 |
| `qa:demo:v1:cache:subjects:{version}` | 带 TTL 的缓存 | 非敏感学科列表 | 减少重复读取；修改后失效 |

仅 AI 队列在首期必须启用；知识入库与导出队列在对应异步功能启用时单独部署消费者。不要把生成、入库、导出混入一个队列后再指望 Redis 自动提供业务优先级。

启动时幂等创建 Stream 消费组；首次建组从 `0-0` 开始读取已有积压，而不是用 `$` 跳过历史未处理任务。每个 Worker 使用不同 consumer 名称，并先处理自身未确认投递和到期接管，再接收新消息。仅在有可用执行槽时读取少量任务，避免一口气把所有任务放进自身 PEL 却不执行。阻塞读取连接与心跳、ACK、普通 Redis 操作使用独立连接池额度。

同一 Stream 的同一消费组让消费者分担消息，并非向每个实例广播。SSE 广播不能用单一共享消费组取代：每个 API 实例可订阅提示通道，且定时从 MySQL 补查各自连接用户的事件。Redis Pub/Sub 断线时可能丢提示，所以只作为唤醒信号。[Redis Streams 机制](https://redis.io/docs/latest/develop/data-types/streams/)、[Pub/Sub 投递语义](https://redis.io/docs/latest/develop/pubsub/)

队列只传轻量信封，不放题目全文、教材全文、模型密钥或用户令牌。示例：

```json
{
  "schema_version": 1,
  "task_id": "job_demo_01",
  "job_type": "ai.generate",
  "generation_id": "g_demo_01",
  "session_id": "s_demo_01",
  "revision": 1,
  "dispatch_version": 1,
  "request_id": "req_demo_01"
}
```

Worker 根据 task_id 从 MySQL 加载并核对关联字段，不把队列载荷直接当作权限证明。无法解析的消息进入可追踪的坏消息记录，不无限循环重读。

### 13.6 从入队到 ACK 的完整规则

1. **事务建单。** API 锁定会话行，检查身份、revision、活动槽位和幂等键；同事务写用户消息、占位消息、generation、task_job 和 Outbox，提交后返回任务 ID。API 不需等待 Redis 在线才能确认“已登记”，但必须显示 queued 而非“正在回答”。
2. **派送。** Dispatcher 抢占已到期 Outbox 行，登记短租约与 owner_token 后立即提交；事务外执行 XADD；成功后以 owner_token 条件更新 sent。不能把 Redis 调用放在 MySQL 行锁事务里。XADD 成功但 sent 未写回可能重复派送，因此必须按 task_id 和 dispatch_version 去重。
3. **领取。** Worker 通过 `XREADGROUP ... >` 接收投递，读取 MySQL 并锁定会话和任务；只领取当前 dispatch_version、非终态、revision 有效且尚无有效租约的任务，写入新 execution_token、lease_until、attempt 与 running 后提交。
4. **执行。** Worker 在事务外运行 LangGraph，定期以当前 token 条件续约 MySQL。不能在外部模型调用期间持有数据库锁。工具参数重新做服务端授权检查。
5. **提交。** 审核通过，或确定自动转教师时，重新锁定相关行并核对 token、有效租约、revision 与状态，原子写入最终结果、事件、Outbox 和任务终态，并释放会话活动槽位。取消或被新执行者接管的旧 Worker 不得提交。
6. **确认。** MySQL 结果成功提交后才 XACK。XACK 失败可重投，下一次读取终态只需确认，不重复生成、派教师或插入正式消息。XACK 移除该消费组的待确认记录，不等于删除 Stream 条目。[Redis XACK 说明](https://redis.io/docs/latest/commands/xack/)
7. **补偿。** Reconciler 周期扫描 MySQL 中未派送、长时间未领取、租约过期和超过业务时限的任务。它只对仍符合条件的任务变更派送轮次或发起转接，写 Outbox 后再派送，避免直接改队列却遗漏业务记录。

Redis 投递按“至少一次 + 业务幂等”设计，不承诺端到端 exactly-once。Worker 崩溃后可能重复调用外部模型、产生额外费用；本设计保证旧结果不能重复发布，不能保证外部供应商只计费一次。供应商支持幂等键时可额外使用。

### 13.7 超时、重试、租约与死信

**三类超时分开处理：** queue_deadline_at 限制排队；单次执行时限限制一次 Agent 调用；deadline_at 限制该任务从首次建单起的总体预算，包含排队与退避。重试不重置总体预算。

Worker 建议每 10 秒续约一次，MySQL 租约 30 秒，Redis PEL 空闲 90 秒后可由恢复进程尝试 XAUTOCLAIM。Stream 空闲时间不代表业务租约：长任务可能仍在运行，接管投递后必须检查 MySQL，不能看到空闲就重新调用模型。若任务还有有效租约，不重复执行；仅在确认另一合法执行者持续持有租约、且有 MySQL 补偿机制时确认重复投递，否则保留等待复查。[XAUTOCLAIM 接管说明](https://redis.io/docs/latest/commands/xautoclaim/)

续约必须同时检查当前 token、running 状态、未过期租约和总体截止时间；丢失租约后不能自行续回。重排只能由持有合法 MySQL 条件更新权的协调者执行，原执行者的任何提交都要被拒绝。Reconciler 自身不依赖 Redis 消费消息触发，应独立按数据库时钟周期运行；Redis 全部不可用时仍能处理已登记任务的排队超时和教师转接。

| 情况 | 处理策略 |
| --- | --- |
| 无匹配知识、证据不足、校验失败 | 按 7.5 节分流，不走技术重试 |
| 短暂连接失败、供应商可重试 429/5xx | 未发布草稿可有限重试，总尝试最多 3 次且总预算不超时；尊重 Retry-After |
| 模型硬超时、密钥无效、配置错误、总时限耗尽 | 停止 AI，尝试转教师；不反复用同样配置调用 |
| 租约过期或 Worker 崩溃 | Reconciler 条件抢占并换 token；尚有次数与预算可重排，耗尽则转教师 |
| MySQL 提交成功但 ACK 失败 | 重投只校验终态并 ACK，不重新处理 |
| Redis 故障 | Outbox 留在 MySQL 等恢复；超过排队时限由 Reconciler 直接调用 MySQL 教师接管服务 |
| 转接自身写库失败 | 不宣称成功；记录可恢复的失败状态或日志，数据库恢复后补偿，页面明确未成功 |

重试等待建议为 2 秒、8 秒并加入随机抖动，具体受 Retry-After 和剩余总体预算约束。MySQL task_jobs.next_run_at 为权威计时，调度进程扫描到期行并在事务内创建下一 dispatch_version 的 Outbox，再确认旧投递。此处不声称 Redis Streams 自带延迟任务调度；也不让 Worker 长时间 sleep 占住并发槽位。

技术尝试耗尽的任务在同一 MySQL 事务内标记 task_job.dead，并尝试创建教师任务；成功后 generation 为 handed_off，不能因“任务执行失败”而漏转教师。失败原因及次数写入 dead 记录，Outbox 再镜像到死信 Stream。Redis 不可用时 dead 记录仍保留在 MySQL。

人工重放死信必须校验原问题是否已取消、是否已被教师接管及用户意愿。不得将旧 dead 任务直接恢复 running；确需重做时创建关联原任务的新 generation，重新争取会话活动槽位并保留审计。

### 13.8 教师待答列表和学生推送

教师待答列表保存在 MySQL handoffs，不使用 `LPOP` 等操作取走后就认为教师已领取。领取时锁定会话与任务，检查 teacher_id、status 和学科权限，同事务写入归属；多人领取只有一个成功，Redis 上的列表或排序集合即使存在也只是可重建索引。

自动转教师由当前 Worker 或 Reconciler 直接执行受约束的 MySQL 领域事务，不依赖另一个 Redis 消费者在线才能建单。Redis 故障可能延迟通知，但不应阻止 MySQL 可用时登记教师任务。

教师回复先写 MySQL 消息与 events，再发提示；SSE 网关收到提示后按当前用户游标读数据库。若提示丢失，建议每 2 秒补查活跃连接用户的事件并合并查询；同一用户的多个连接共享查询结果以控制数据库压力。此降级可能超过正常推送目标，必须记录。

### 13.9 持久化、容量与运行边界

Redis 建议启用 AOF 并挂载持久卷；如采用 everysec，故障时仍可能损失最近写入，必须靠 MySQL Outbox 与任务对账恢复。Outbox sent 只表示派送成功，不作为业务完成标志；对 queued 且长时间无有效执行者的任务，Reconciler 在 MySQL 换派送轮次后重发，旧消息到达时识别为过期。

队列 Redis 使用 noeviction，缓存增长不可挤掉任务数据；真实部署建议队列与可淘汰缓存分开实例。Redis 私网访问、独立凭证，不将服务直接暴露给浏览器。

禁止为 Stream 简单设置很短 TTL 或盲目 MAXLEN 裁剪：可能删除未处理消息载荷。清理程序必须兼顾消费组未读位置、PEL、保留时间和 MySQL 终态；原型可先不自动裁剪，配置容量上限告警，达到配额则拒绝新任务或按已登记任务走超时转接，不能无限占用内存。清空教师待接列表不能通过删除 Redis 键实现。

原型仅演示 RAG 与可靠执行链路，队列设计参数为起点，不是压测结论。真实上线按任务到达率、平均执行时间与供应商并发额度设置 Worker 数量，并将 MySQL 连接池总量纳入容量预算。

### 13.10 Milvus 集成部署与运维

**日常原型模式：** MySQL、Redis、API、AI Worker 与调度进程照常运行，检索为 mock，不强制启动 Milvus。页面标识模拟来源。

**向量集成模式：** 启用单独 Compose 配置，增加 Milvus Standalone、匹配版本的 PyMilvus 和 KB Worker，并使用获授权的样例教材。可以用固定测试向量验证连接和队列协议，但此类测试不能证明教材语义检索质量；后者必须使用真实嵌入模型与题集。

Milvus Standalone 并不一定只有一个容器：应从锁定版本的官方 Compose 获取 Milvus、元数据服务及对象存储等配套依赖。当前官方 Compose 文档展示 etcd 与 MinIO；不手工混搭不同版本依赖，不假设应用 Redis 可以替代 Milvus 内部组件。版本与部署布局可能变化，实施时锁定服务镜像、SDK 和 Compose 文件并联调。[官方 Compose 部署](https://milvus.io/docs/install_standalone-docker-compose.md)

本机 Windows 建议使用启用 WSL 2 的 Docker Desktop 运行相应 Linux 容器。Milvus 单独消耗内存、CPU 和磁盘，不能把 MySQL 与 Redis 的既有资源预算视为足够；为避免与其他应用竞争，先按所选版本要求检查资源，再以教材规模实测，不在本设计预设未经验证的低内存运行承诺。[安装前提](https://milvus.io/docs/prerequisite-docker.md)

启动与就绪顺序：MySQL 迁移与权限 → Redis 消费组 → Milvus 连接与目标 database → Collection Schema 与维度核对 → 索引创建和 load 状态 → 小样本检索探针 → KB Worker / AI Worker。mock 模式不以 Milvus 状态阻塞 API；milvus 模式的检索就绪检测需覆盖集合可搜索，不能只检测端口打开。教师接口仍独立可用，不因检索故障整体退出。

Milvus、etcd、MinIO 和应用各自数据卷分开管理。生产启用鉴权、最小权限和合适的传输保护；只开放必要私网端口，修改官方示例凭据。应用原文件存储与 Milvus 内部对象存储使用独立 bucket/凭证和生命周期规则，不能把内部索引对象当原教材备份。

监控 Milvus 请求耗时、超时、集合加载、索引构建、内存、磁盘与检索错误；同时记录嵌入失败、版本不匹配、MySQL 回查剔除率及发布延迟。零候选是业务结果，连接错误和维度错误是服务故障，不能都记录成“知识库没有答案”。

备份保存 MySQL、原教材、分片清单、模型与分片规范、发布指针和 Milvus 索引构建映射。Milvus Backup 可作为集合备份工具，须锁定与服务端兼容的版本并演练恢复；恢复后核对集合名称、维度、加载状态、权限和 MySQL 发布指针，必要时从正文重建。[Milvus Backup](https://milvus.io/docs/milvus_backup_overview.md)

Standalone 是单节点部署选择，不代表高可用。后续根据容量与可用性目标再评估分布式 Milvus 或托管服务，不能仅因向量库更换就宣称生产容灾完成。

## 14. 观测与告警

关联标识贯穿 HTTP、任务、模型和推送：`request_id`、`session_id`、`generation_id`、`handoff_id`。指标按环境和 Provider 区分模拟与真实数据。

记录首段耗时、完成耗时、失败率、取消率、知识无结果率、引用无效率、自动转接原因分布、转接成功率、误转率、无依据答案漏检率、领取等待时间、教师首次回复时间、模型令牌与费用。误转率与漏检率须基于人工标注样本计算，不能由模型自行上报。教学改进只使用经授权且脱敏的聚合数据。

建议故障演示规则：连续三次 readiness 失败触发状态异常；5 分钟窗口请求不少于 20 次且错误率超过 5% 触发错误提示；人工队列等待超过配置阈值触发队列提示。原型只显示站内演示告警，正式通知通道、接收人和时段由业务确认。

公开健康接口返回摘要；数据库地址、异常栈和连接信息仅对获授权运维可见。管理页面状态轮询建议 30 秒并在页面隐藏时暂停，不让每个学生频繁探测全部基础设施。

## 15. 测试计划与需求追踪

### 15.1 分层验证

| 层次 | 必测内容 |
| --- | --- |
| 单元 | Agent 节点路由、工具白名单、检索上限、证据门槛、学科约束、引用校验、超时和取消 |
| API 合约 | 输入与错误结构、幂等冲突、分页游标、SSE 编码和终态 |
| 数据集成 | MySQL 真实事务、并发领取、同会话任务唯一性、清空 revision 隔离、用户事件序号提交顺序 |
| 权限 | 两学生互不可见、未领取教师不可回复、管理员导出二次鉴权 |
| 端到端 | 学生提问、模式切换、教师领取回复、学生刷新补取、管理学科 |
| 异常与恢复 | 断线重连不重复生成、取消后晚到 token、Outbox 双写窗口、Redis 重启、Worker 租约与死信恢复 |
| 前端 | 手机布局、输入法、键盘、长公式、长消息、滚动位置 |
| 性能 | 按第 11 节固定样本执行，输出环境和原始指标 |

### 15.2 原型验收用例

1. 学生 A 首次提问后刷新，问题与回答均存在；学生 B 看不到该会话。
2. 纯问候快速回复；混合问候与课程问题正常进入问答链路。
3. 普通模式显示完整审核答案；流式模式审核后逐段输出，保留换行与公式；审核前无课程答案泄露。
4. 同一请求因网络重发时只创建一个任务；订阅重连不再次生成。
5. 检索或草稿阶段停止，任务成为 cancelled 且迟到结果不得发布；审核结果已提交后停止分段展示，任务保持 completed，刷新可读取完整答案。
6. 回答中清空历史，旧任务和旧教师回复都不能恢复已清空内容。
7. 两个会话交替切换，增量各自进入正确消息，界面不串话。
8. 连续加载历史时无重复、漏项或滚动跳动；API 倒序数据在页面正序展示。
9. 学科停用后新提问得到明确提示，历史仍可读取原学科快照。
10. 两名演示教师同时领取，只允许一人成功；未领取者回复被拒绝。
11. 人工接管取消 AI，教师回复落库后推送；学生离线再登录可补取。
12. 模拟知识无结果、服务超时和导出失败均展示真实状态，不伪造成功。
13. 学生反馈可更新，导出为脱敏数据；模拟回答和示例来源始终可识别。
14. 限定教材且知识库无匹配时，有限重查后自动创建教师任务，学生无需再次点确认。
15. 返回看似相关但不支持关键结论的材料时，不输出课程答案，自动转教师。
16. 模型试图跳过检索直接回答、伪造引用或声称“老师马上回复”时，后端阻止发布并按规则转接。
17. 答案检查失败时，学生从未收到内部草稿；只收到实际转接状态。
18. 无教师在线时任务保持 pending；转接数据库写入失败时提示失败，不显示“已转接”。
19. 用户重复发送或网络重试不造成重复教师任务；已有任务复用，迟到 AI 输出被丢弃。
20. Vue 页面与业务源码使用 `.vue`、`.js`，开发启动与打包不要求 TypeScript 业务文件。
21. 所有持久化与并发测试使用 MySQL；关闭 API 后，独立 Worker 仍可完成任务并落库，页面重连后可取回结果。
22. 提交任务后立即停止 Redis，MySQL Outbox 仍在；恢复 Redis 后任务被派送，超过排队时限的任务按规则转教师。
23. XADD 后、Outbox sent 写回前使 Dispatcher 崩溃，恢复后即使重复投递，也只发布一次正式答案或建立一个教师任务。
24. Worker 运行时退出，租约过期后另一 Worker 接管；旧 Worker 恢复后提交因 token 过期被拒绝。
25. MySQL 完成提交后模拟 XACK 失败，重投不再调用模型，不重复推送教师回复。
26. 任务排队或 retry_wait 期间取消，再收到旧投递时只确认跳过；不恢复回答，不重复占用活动槽位。
27. 非通用题无匹配转教师，不消耗技术重试；短暂故障超过尝试次数进入 MySQL dead 记录并尝试转教师。
28. Pub/Sub 通知丢失，学生通过持久事件补查仍收到教师回复；两个 API 实例不能因为共享消费组而漏送各自用户。
29. Redis 数据清空后，根据 MySQL queued/running/Outbox 状态恢复派送；已终结任务不重新执行。
30. 并发写入同一用户事件时无序号跳过导致的永久漏收；同一消息多连接读取按游标去重。
31. Milvus 集成模式下，以同一嵌入模型写入样例教材并检索，返回 ID、正文哈希、版本及引用定位均与 MySQL 对齐。
32. 查询向量维度、模型或集合配置错误时拒绝调用或发布答案，并尝试转教师；不静默切回 mock 检索。
33. 模拟 Milvus 断连、集合未加载、嵌入超时和无匹配四种情况，分别记录故障原因；均不能输出猜测性课程答案。
34. KB Worker 在部分 upsert 后崩溃，重投同版本任务不会重复扩充有效实体，预期分片清单与索引结果可对账。
35. 教材下架后保留旧向量，查询端仍不能把旧资料交给模型；生成过程中撤回资料，发布前复核能阻止旧依据答案。
36. 新集合构建或加载失败时不切换 MySQL 发布指针；切换新嵌入模型后查询使用相同模型空间，回滚后使用原配置。
37. 独立 KB Worker 写入后由另一 AI Worker 检索，在设定一致性与发布检查下读取预期新数据，不误认为客户端 Session 跨进程共享。
38. 从备份恢复或从原教材重建后，按相同题集对照检索与引用；mock-only 运行无需 Milvus，milvus 模式依赖异常明确可见。

### 15.3 PRD 功能映射

| PRD 条目 | 本文设计位置 | 原型验收重点 |
| --- | --- | --- |
| 2.1.1 首页访问 | 5.1、11.1、11.3 | 首屏、移动端、三步内提问 |
| 2.1.2.1 会话创建 | 5.1、6、10.2 | 无感创建、多会话、后端 ID |
| 2.1.2.2 历史查看 | 6、9、10.2、15.2 | 稳定分页、顺序、持久化与导出 |
| 2.1.2.3 历史清除 | 6.3 | 确认、立即生效、旧任务隔离 |
| 2.2.1 问答查询 | 7、11.2 | Agent 理解与工具调用、证据检查、自动转教师；真实质量后续验收 |
| 2.2.2.1 即时回答 | 10.3、11.1 | 完整结果、超时转任务 |
| 2.2.2.2 流式回答 | 6.3、7.7、10.4 | 审核后分段、停止、失败与重连 |
| 2.2.3 智能识别 | 7.1 | 纯问候与混合意图区分 |
| 2.2.4 学科过滤 | 7.3 | 多学科、跨学科、停用校验 |
| 2.3.1 系统状态监控 | 13、14 | 健康检查与演示告警 |
| 2.3.2 学科管理 | 5.3、7.3、10.2 | 启停与动态生效 |
| 2.3.4 人工介入 | 8、10.5 | 教师接口、接管互斥、准确送达 |
| 3 产品原型设计 | 5 | 学生、教师、管理三端可运行 |
| 4.1 易用性 | 5、11.3 | 输入、反馈、失败恢复 |
| 4.2 响应性 | 11.1 | 区分首段和完整响应 |
| 4.3 可访问性 | 11.3 | 设备、浏览器、键盘与读屏 |

## 16. 实施顺序与评审事项

### 16.1 建议实施顺序

| 阶段 | 交付物 | 完成条件 |
| --- | --- | --- |
| P0 契约与基础设施 | 交互稿、OpenAPI、MySQL 迁移、Redis Streams、Outbox 与 Worker 骨架、演示题集 | 三端流程可评审，独立后台执行和故障恢复链路可验证 |
| P1 学生闭环 | Vue + JavaScript、演示身份、LangGraph 模拟 Agent、检索检查、取消与历史 | 通过用例 1–9、20；无依据分支不发答案 |
| P2 教师与管理 | 自动转接、领取、回复、推送、学科、反馈与导出 | 通过用例 10–19，验证无教师与转接失败场景 |
| P3 原型验收 | 自动化报告、演示脚本、本地启动说明、队列故障注入报告；Milvus 可选集成环境 | PRD 映射与用例 21–30 通过；启用向量集成时增加 31–38，不能用 mock 结果代替 |
| P4 真实接入 | 获授权教材入库、Milvus 与嵌入模型、真实聊天模型、正式身份与恢复 | 必须通过 31–38、真实检索和答案质量评测、权限测试与运行评审 |

工作量与排期在确认页面范围、开发人数和已有可复用组件后估算，本文不虚设工期。

### 16.2 不阻塞原型的待确认事项

| 事项 | 当前建议 | 必须明确的阶段 |
| --- | --- | --- |
| 原型问答内容 | 使用虚构例题与明确标注的示例资料 | P0 选定演示题集 |
| 学段与首批学科 | 演示数学、语文、英语，配置可扩展 | 真实教材接入前 |
| 评分与性能口径 | 采用第 11 节建议，模拟与真实分开 | 原型及质量验收前 |
| 正式账号 | 优先机构账号接入；是否允许访客待定 | P4 前 |
| 模型供应商与预算 | 保持 Provider 可替换，不预定供应商 | 付费或真实模型接入前 |
| 教师排班与时限 | 原型演示领取，不承诺全天人工服务 | P4 前 |
| 数据保留与删除 | 原型仅虚构数据；生产配置独立评审 | 真实数据接入前 |
| 部署位置与规模 | 原型单机；生产按实测容量扩展 | 部署设计前 |
| 图片、语音和 OCR | 首期不实现，另建需求 | 纳入新版本前 |

### 16.3 本文验证边界

本文依据提供的 PRD、用户已确认范围以及当前仓库的静态检查编写。本次交付为技术文档，未新增应用功能、未运行原型、未实测真实模型质量或性能，也未变更现有部署。上述接口、表结构、阈值和技术选型均需在后续实现及评审中验证。

实现前需核对工具调用、结构化输出、状态持久化与前端插件的具体版本兼容性，本设计不锁定未经验证的框架版本。

### 16.4 本版审阅修订记录

| 审阅问题 | 本版修改 |
| --- | --- |
| 未体现 RAG Agent 与不会答就转教师 | 第 7 节定义 AI 理解、工具调用、检查、有限重查及自动转教师；第 6、8、9、10、11、13、15 节同步状态与验收 |
| 不想使用 TypeScript，希望 Vue | 第 3 节改为 Vue 3 + JavaScript、Vue Router、Pinia；目录使用 `.vue` 与 `.js` |
| 架构与目录不易理解 | 第 3.2 节添加中文分工图与职责表，第 3.3 节逐项解释目录，第 7.1 节添加业务流程图和具体例子；配套 PNG 随文档保存 |
| 改用熟悉的 MySQL | v0.3 原型与后续数据库统一 MySQL，补充 InnoDB 事务、活动槽位、行锁、索引与事件游标规则 |
| 需要 Redis 队列设计 | v0.3 新增第 13.4–13.9 节：Streams 消费组、Outbox、Worker、ACK、租约、重试、死信和补偿；同步部署图与验收 |
| 向量库改为 Milvus | v0.4 统一目标向量库，新增第 7.8–7.11 节与 13.10 节，补充 Collection、嵌入规范、发布一致性、幂等入库、迁移回滚、部署与验收；更新配图 |


## Agent 配置与运行记录（2026-12-15）

应用层策略、复核规则和提示词分别在 agents/policy.py、verifier.py、prompts.py。services/model_retry.py 统一管理单次执行内的聊天重试，services/agent_trace.py 负责任务结束后批量写入 agent_execution_logs。管理员在管理工作台可按答疑编号查阅节点，API 为 GET /api/v1/admin/agent-logs 及 GET /api/v1/admin/agent-logs/{generation_id}。配置默认值、分流图及验证范围见[实施明细](agent-policy-implementation.md)。
