# 知问学堂后端 Java 化改造实施文档与项目计划

> **文档版本**：v1.0（可执行基线方案）  
> **对应需求**：[知问学堂后端 Java 化改造需求说明](知问学堂后端Java化改造需求说明.md)  
> **编制日期**：2026-12-24  
> **约束说明**：本文档仅定义实施架构、契约规范、阶段步骤与优化建议，**当前阶段不对现有代码做任何修改**；待甲方评审确认后按阶段推进。

---

## 1. 总体结论与目标架构

### 1.1 架构原则
- **Java 唯一权威写入**：Spring Boot 统一承接 REST/SSE、鉴权、会话、消息、教师任务、教材发布状态、事务与审计；Python 不再直接写任何业务状态表。
- **Python 专注 AI 内核**：保留现有 LangGraph、提示词、跨模型生成/复核、MinerU 解析、Embedding 与 Milvus 检索能力，收缩为**无业务状态写权限的内部 Agent & 知识加工服务**。
- **Vue 3 零重写兼容**：对外路径、Cookie/CSRF、幂等头、错误体结构与 SSE 事件名尽量保持 100% 兼容，前端不感知 LangGraph 内部节点名。
- **模块化单体起步**：首期采用 **Spring Boot 单体 + 清晰包边界**（参考 Spring Modulith 分模块规范），不引入 Nacos/Sentinel/服务网格等重型微服务治理组件。

### 1.2 部署拓扑（Docker Compose）

```mermaid
flowchart TD
    U["学生 / 教师 / 管理员"] --> F["Vue 3 前端"]
    F --> GW["统一入口（Nginx 反向代理）<br/>按路由灰度切流"]
    GW -->|主业务流量| JB["Spring Boot 业务后端<br/>(edu-rag-server :8080)"]
    GW -.->|灰度回退保留| LEG["FastAPI 旧业务路由<br/>(退役前临时保留)"]
    JB --> DB[("MySQL 8.4<br/>唯一业务事实库")]
    JB --> R[("Redis 7.4<br/>Streams 队列 / PubSub 事件 / 登录限流")]
    JB --> MINIO[("MinIO<br/>教材原文件（建议迁移）")]
    R --> PW["Python Agent Worker<br/>(LangGraph)"]
    R --> PKB["Python KB Worker<br/>(MinerU / Embedding)"]
    JB -->|内部同步/管理调用<br/>HMAC 或 Service Token| PA["Python Agent 内部 API<br/>(仅内网 :8910)"]
    PW --> MV[("Milvus<br/>已发布向量索引")]
    PKB --> MV
    PKB --> MINIO
    PW --> LLM["硅基流动 / OpenAI 兼容模型"]
    PW -->|带 execution_token 回传结果<br/>或写结果 Stream| JB
```

### 1.3 推荐技术选型（贴合现有代码，降低迁移阻力）

| 层级 | 选型建议 | 选型理由 |
| --- | --- | --- |
| 运行时与框架 | **Java 21 LTS + Spring Boot 3.4.x** | 虚拟线程适配高并发 SSE/IO，生态成熟 |
| 模块边界 | **Spring Modulith**（仅逻辑边界校验，不强拆微服务） | 清晰隔离 `identity` / `session` / `handoff` / `knowledge` / `agent-bridge` / `admin` 模块 |
| 数据访问 | **MyBatis-Plus 或 Spring `JdbcClient` + Flyway** | 现有大量 SQL 含 `FOR UPDATE`、`SKIP LOCKED`、`JSON` 与复合索引，SQL 可控性优于重 ORM |
| 密码兼容 | **Spring Security + `Argon2PasswordEncoder`** | 兼容现有 `argon2-cffi`（Argon2id）哈希，**老用户无需重置密码** |
| 异步与事件 | **Spring Data Redis (Lettuce)** | 复用 Redis 7.4 Streams 与 Pub/Sub，实现任务派送与 SSE 实时推送 |
| 契约与文档 | **SpringDoc OpenAPI 3** | 对齐并导出 `/openapi.json`，配合 Java/Python 契约测试 |
| 观测与追踪 | **Micrometer + OpenTelemetry + 结构化 JSON 日志** | 全链路透传 `trace_id`（MDC -> Redis Header -> Python） |
| 内部通信 | **Redis Streams（主任务异步）+ 内部 HTTP（同步探活/取消）** | 复用现有 Outbox/租约可靠性模型，避免长任务占用 HTTP 线程 |

---

## 2. 现有系统资产盘点与迁移归属

### 2.1 现有 API 模块迁移映射（共 11 个路由文件）

| 现有 FastAPI 文件 | 主要接口前缀/路径 | 迁移至 Java 模块 | 优先级 | 备注 |
| --- | --- | --- | --- | --- |
| `routes/health.py` | `/health/live`, `/health/ready` | `common/health` | P0 | 聚合检查 MySQL、Redis、Python Agent 探活 |
| `routes/subjects.py` | `GET /subjects` | `catalog` | P0 | 只读，最适合做首个切流验证接口 |
| `routes/identity.py` | `/auth/sign-in`, `/me`, `/auth/change-password`, `/auth/sign-out` | `identity` | P0 | 保留 `qa_session` Cookie、SHA-256 摘要、CSRF、5分钟8次失败限流 |
| `routes/users.py` | `/auth/register/{role}`, `/me/profile`, `/admin/users` 等 | `identity` | P1 | 含邀请码、教师注册审核与批量账号管理 |
| `routes/agent_logs.py` | `/admin/agent-logs`, `/outcomes/summary`, `/{generation_id}` | `observability` | P1 | 只读查询，建议新增 token/成本聚合字段 |
| `routes/handoffs.py` | `/handoffs`, `/claim`, `/release`, `/cancel`, `/resolve`, `/replies` | `handoff` | P1 | 严格事务与认领超时释放逻辑 |
| `routes/sessions.py` | `/sessions`, `/clear`, `/messages`, `/generations`, `/handoffs` | `qa` | P2 | 核心域，含 `revision` 乐观控制与幂等键 |
| `routes/generations.py` | `/generations/{id}`, `/cancel`, `/retry` | `qa` | P2 | 绑定 `execution_token` 与取消信号 |
| `routes/messages.py` | `PUT /messages/{id}/feedback` | `qa` | P2 | 迁移同时建议接入坏例回流标签 |
| `routes/events.py` | `GET /events`（SSE） | `realtime` | P2 | **重点优化**：改为 Redis Pub/Sub 推送 + 断线按 `Last-Event-ID` 补帧 |
| `routes/admin.py` | `/admin/subjects`, `/metrics`, `/log-exports`, `/admin/knowledge/**` | `admin` / `knowledge` | P2 | 教材上传改为对象存储直传或流式落 MinIO |

### 2.2 数据表读写责任矩阵（关键红线：禁止无协调双写）

> **迁移特别注意**：当前 `prototype/api/app/auth/password.py` 在启动时会动态 `ALTER TABLE users`（补充 `username`, `password_hash`, `status`, `must_change_password`, `last_login_at`, `created_at`, `updated_at`）并创建 `account_sessions`（`LIKE identities`）。**Flyway 基线脚本（`V1__baseline.sql`）必须从运行中的真实 MySQL 导出现状 DDL，严禁仅照搬 `schema.sql`。**

| 数据类别 | 涉及表 | Java 权限 | Python 权限 | 迁移后约束 |
| --- | --- | --- | --- | --- |
| 用户/会话/权限 | `users`, `account_sessions`, `identities`, `user_profiles`, `registration_requests`, `invitation_codes`, `subjects`, `teacher_subjects`, `user_operation_logs` | **读写（唯一权威）** | 无权限 | Python 仅接收 Java 签发任务中的 `user_id` 与 `subject_ids` |
| 会话与消息 | `sessions`, `messages`, `answer_kinds`, `answer_modes`, `feedback`, `audit_log` | **读写（唯一权威）** | 无权限 | Python 上下文由 Java 打包入任务载荷 |
| 任务与调度 | `generations`, `task_jobs`, `outbox_events`, `dispatch_leases`, `job_schedule`, `dead_jobs`, `idempotency_records` | **读写（唯一权威）** | 无权限 | Redis Streams 为传输通道，MySQL 状态机由 Java 独占提交 |
| 教师接管 | `handoffs`, `handoff_context`, `handoff_claims` | **读写（唯一权威）** | 无权限 | Python 只能返回 `suggested_action=handoff`，是否建单由 Java 判定 |
| 实时事件与导出 | `events`, `export_jobs`, `export_files` | **读写（唯一权威）** | 无权限 | Python 不写 `events` 表 |
| 教材元数据与发布 | `kb_books`, `knowledge_ingest_jobs`, `kb_chunks`, `kb_publications`, `kb_outbox`, `kb_originals` | **读写（唯一权威）** | 无权限（通过结果契约回传） | 知识加工完成后回传分片与 `content_hash`，由 Java 入库并供管理员审核发布 |
| Agent 执行轨迹 | `agent_execution_logs` | **读 / 写入落库** | 仅随结果返回或发事件流 | 统一使用 `task_id`（即 `generation_id`）和 `trace_id` 关联 |
| 向量索引 | Milvus Collection | 只读校验元数据 | **写（仅构建）/ 读（仅查已发布版本）** | 查询条件强制限定 Java 传入的 `published_versions` 列表 |

> **关键设计**：将 `kb_books` / `kb_chunks` 的写权限也收归 Java 后，Python 在整个系统中**可以彻底去掉 MySQL 数据库连接凭证**（最小权限原则），安全边界极其清晰。

### 2.3 必须保持兼容的细节清单
1. **Cookie 与认证**：Cookie 名保持 `qa_session`（`HttpOnly`, `SameSite=Lax`）；库内存 SHA-256 摘要；写请求校验 `X-CSRF-Token`；`must_change_password=true` 返回 `403 PASSWORD_CHANGE_REQUIRED`。
2. **错误响应格式**：保持 `{"error": {"code": "...", "message": "...", "request_id": "...", "retryable": false}}`。
3. **幂等键**：支持 `Idempotency-Key` 请求头，指纹冲突返回 `409 IDEMPOTENCY_CONFLICT`。
4. **SSE 对外事件**：保留 `generation.queued`, `generation.started`, `agent.status`, `message.delta`, `message.completed`, `generation.cancelled`, `generation.failed`, `generation.handed_off`, `handoff.updated`, `teacher.message.created`, `session.cleared`，**绝不暴露 LangGraph 内部节点名**。
5. **时间口径统一**：全库统一使用 **`UTC_TIMESTAMP(6)`**，彻底修复当前 `workers/knowledge.py` 使用 `NOW(6)` 与 `runner.py` 使用 `UTC_TIMESTAMP(6)` 混用的历史 Bug。

---

## 3. Java 与 Python 服务契约规范（v1）

采用 **“异步主通道（Redis Streams）+ 轻量控制通道（内部 HTTP）”**：
- `qa:v1:stream:agent-tasks`：Java → Python 派送问答任务
- `qa:v1:stream:agent-results`：Python → Java 回传任务进度与最终结果
- `qa:v1:stream:kb-tasks` / `qa:v1:stream:kb-results`：教材解析/向量化任务与结果
- 内部 HTTP（`:8910`，HMAC-SHA256 签名 + 时间戳防重放）：`/internal/v1/health`, `/internal/v1/tasks/{task_id}/cancel`

### 3.1 问答任务请求契约（`AgentTaskRequest v1`）

```json
{
  "schema_version": "1.0",
  "task_id": "gen_2f8c9a...",
  "trace_id": "tr_91ab03...",
  "execution_token": "tok_7e4d12...",
  "session_id": "ses_8821c0...",
  "revision": 3,
  "user_id": "student",
  "subject_ids": ["math"],
  "published_versions": [
    {
      "document_id": "doc_01",
      "job_id": "job_01",
      "subject_id": "math",
      "grade": "九年级",
      "edition": "人教版",
      "index_build_id": "sha256..."
    }
  ],
  "question": "第二步为什么除以 2？",
  "conversation": [
    {"role": "user", "content": "解方程 2x+4=10"},
    {"role": "assistant", "content": "移项得 2x=6，两边除以 2 得 x=3。"}
  ],
  "clarification_count": 0,
  "deadline_utc": "2026-12-24T02:35:00Z",
  "options": {
    "general_answer_enabled": true,
    "max_retrieval_attempts": 2,
    "max_clarification_rounds": 2,
    "max_correction_attempts": 1
  }
}
```

### 3.2 问答任务结果契约（`AgentTaskResult v1`）

```json
{
  "schema_version": "1.0",
  "task_id": "gen_2f8c9a...",
  "execution_token": "tok_7e4d12...",
  "trace_id": "tr_91ab03...",
  "status": "completed",
  "answer": "因为未知数 x 的系数是 2……",
  "answer_kind": "general",
  "suggested_action": "publish",
  "reason_code": null,
  "clarification_count": 0,
  "citations": [
    {
      "chunk_id": "chk_...",
      "document_id": "doc_01",
      "version": "job_01",
      "publication_revision": 2,
      "subject_id": "math",
      "title": "初中数学核心知识·方程与不等式",
      "chapter": "一元一次方程",
      "page": 12,
      "end_page": 12,
      "content_hash": "sha256...",
      "snippet": "等式两边同时除以同一个不为 0 的数……"
    }
  ],
  "route_meta": {
    "strategy": "general",
    "retrieval_attempts": 0,
    "standalone_question": "解方程 2x+4=10 时第二步为什么除以 2？"
  },
  "metrics": {
    "chat_model": "Qwen/Qwen2.5-32B-Instruct",
    "verifier_model": "deepseek-ai/DeepSeek-V3",
    "prompt_tokens": 620,
    "completion_tokens": 185,
    "retrieval_ms": 0,
    "llm_ms": 3420
  },
  "trace_events": [
    {"node": "understand", "attempt": 1, "status": "ok", "reason_code": null, "duration_ms": 1120, "details": {}}
  ],
  "started_at": "2026-12-24T02:34:01.120Z",
  "completed_at": "2026-12-24T02:34:05.380Z"
}
```

### 3.3 标准 `suggested_action` 与 `reason_code` 枚举
- `suggested_action`：`publish` | `clarify` | `handoff` | `retry_later` | `fail`
- `reason_code`（严格分类，方便监控与告警）：
  - 业务/证据类：`student_requested`, `school_information`, `clarification_exhausted`, `conflicting_evidence`, `no_matching_knowledge`, `insufficient_evidence`, `irrelevant`, `answer_verification_failed`
  - 技术/故障类：`queue_timeout`, `agent_timeout`, `llm_timeout`, `llm_rate_limited`, `llm_output_invalid`, `retrieval_unavailable`, `citation_invalid`, `stale_execution`, `internal_error`

### 3.4 状态机与迟到结果防护（Java 提交前必检）

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running: Dispatcher 派送 / Worker 开始
    queued --> cancelled: 学生取消 / 清空会话
    queued --> failed: 排队超时
    running --> completed: 校验 revision + token + 引用通过
    running --> handed_off: 校验通过且触发转教师
    running --> retry_wait: 可重试故障（限流/瞬时超时）
    running --> cancelled: 学生取消 / 清空会话
    running --> failed: 不可重试故障 / 达最大重试次数 / 总超时
    retry_wait --> running: 退避到期重新派送
    retry_wait --> cancelled: 学生取消
    retry_wait --> failed: 总预算耗尽
```

**Java 结果提交校验顺序**（单事务内执行）：
1. 锁定 `sessions` 与 `generations`（`FOR UPDATE`）；
2. 校验 `session.revision == result.revision` 且 `session.active_generation_id == result.task_id` 且 `task_job.token == result.execution_token`；不匹配直接记 `stale_execution` 日志并 ACK 丢弃，**绝不污染当前会话**；
3. 若含 `citations`，二次核对 `kb_books` 仍为 `published`、`subject_id` 匹配且 `content_hash` 一致；若已下架/变更则转为 `insufficient_evidence` 触发澄清或转教师；
4. 原子更新终态、写 `messages`/`answer_kinds`/`events`（并同步 `PUBLISH` 到 Redis Pub/Sub）以及批量写入 `agent_execution_logs`；
5. 任务重试策略：仅对 `llm_rate_limited`、`llm_timeout`、瞬时网络错误重试，最多 2 次（指数退避 2s/8s + 抖动），受 `deadline_utc` 总预算硬约束。

### 3.5 内部服务安全认证
- 所有 Java → Python 内部 HTTP 请求携带：`X-Service-Id: edu-rag-java`、`X-Timestamp`（±60s 窗口）、`X-Signature`（`HMAC-SHA256(secret, method + path + timestamp + body_sha256)`）；
- Python 内部端口不映射至宿主机或公网，仅存在于 Docker 内部网络；
- Redis 消息体同样附带 `sig` 或限定独立密码与 ACL 隔离。

---

## 4. 迁移期间可同步优化的功能清单（控制范围，按高 ROI 分层）

### 4.1 顺手必做（低成本、高收益，不膨胀范围）
1. **SSE 改 Redis Pub/Sub**：Java 重写 `events.py` 时一步到位，彻底消灭每 0.4s 查 2 次 MySQL 的轮询风暴（1000 在线空轮询 QPS 从 5000 降至 0）。
2. **统一 `UTC_TIMESTAMP(6)`**：全库迁移 Flyway 后统一时间基准，消除租约与限流统计潜在的 8 小时偏移。
3. **Python 彻底去 MySQL 依赖**：教材元数据与分片通过结果契约交由 Java 落库，Python 只保留 Milvus + MinIO/临时文件 + LLM 访问权，大幅收敛安全面。
4. **修复 `required` 老会话误标 & 返回 `route_meta`**：在 Java 构造任务与处理结果时，明确只有**当前原话**命中 `MATERIAL`/`PRIVATE` 才允许强制锁死 `required`；前端气泡下方折叠展示答题路径/引用书名。
5. **补齐 Token/耗时统计与 `RateLimited` 真重排**：`agent_execution_logs` 新增 `prompt_tokens`、`completion_tokens`、`chat_model`、`verifier_model`；激活此前死代码的限流重排逻辑。
6. **解除 `subject_ids` 硬上限 `max_length=3`**：支撑后续物理、化学、生物、历史、地理、道法等全学科扩展。
7. **教材原文件迁至 MinIO**：复用 Milvus 栈已有 MinIO 存储 50~150MB 真实 PDF，Java 仅存 `object_key` 与 `file_hash`，避免撑爆 MySQL binlog。

### 4.2 建议紧随迁移后启动（二期演进，不阻塞 Java 化验收）
- **长对话三层记忆**（L1 滑动窗口 + L2 `session_memory` 异步摘要 + L3 会话内长期向量回捞），详设见 [architecture-roadmap.md](architecture-roadmap.md)；
- **智能教师转接软分诊（`evaluate_handoff`）**：学生点击转接先预分诊尝试解决，保留“仍然转接教师”逃生通道；
- **Hybrid Search（BM25/稀疏 + Dense）+ `bge-reranker-v2-m3` 精排 + `grade`/`edition` 前置过滤**；
- **理科确定性计算校验（SymPy）** 与 **Golden Eval 自动化回归集**（激活 `feedback` 表点踩回流）；
- **未成年人安全/心理危机前置护栏**、**启发式引导模式（`tutor_mode`）**。

---

## 5. 分阶段实施计划与具体完成步骤

总估算周期：**8~10 周**（以 1~2 名后端 + 1 名熟悉 Python/AI 的工程师配合估算；单人全栈可按 1.5 倍排期）。

```mermaid
flowchart LR
    P0["阶段 0（W1）<br/>基线冻结与环境"] --> P1["阶段 1（W1-W2）<br/>契约与详细设计"]
    P1 --> P2["阶段 2（W2-W3）<br/>Java 底座与低风险模块"]
    P2 --> P3["阶段 3（W4-W7）<br/>核心业务迁移"]
    P3 --> P4["阶段 4（W7-W8）<br/>Python 瘦身与全面验证"]
    P4 --> P5["阶段 5（W9-W10）<br/>灰度切流与旧路由退役"]
```

### 阶段 0：基线冻结与准备（第 1 周前半）
- **具体步骤**：
  1. 对当前仓库打基线 Tag（如 `pre-java-migration-v1`），备份 MySQL 全量数据与 Milvus 元数据。
  2. 从运行中 MySQL 导出完整真实表结构（含动态扩展后的 `users` 列和 `account_sessions`），形成 DDL 清单。
  3. 确认并冻结现行 `openapi.json`、错误码枚举、SSE 事件样例及 30~50 条 AI 回归评测基线题集（语数外首问/追问/缺题干/越权/转人工）。
  4. 与甲方确认压测目标（并发用户数、P95 延迟口径、资源规格）。
- **交付物**：基线 Tag、数据库快照、真实 DDL 导出、AI 评测基线报告。
- **验收门禁**：基线单测（70/70）与现有联调脚本全通过，备份可恢复演练通过。

### 阶段 1：契约与详细设计评审（第 1 周后半 ~ 第 2 周）
- **具体步骤**：
  1. 定稿 Java 工程目录结构（建议新建 `backend-java/` 与现有 `prototype/api/` 并行，避免干扰运行环境）。
  2. 定稿 `AgentTaskRequest v1` / `AgentTaskResult v1` / `KbIngestTask v1` JSON Schema 及内部 HTTP OpenAPI 文档。
  3. 定稿表结构读写矩阵、Flyway 迁移方案（兼容现有库无损纳管 `baseline-on-migrate`）及任务状态机转换规则。
  4. 定稿 Nginx 按路由前缀灰度切流表和 5 分钟回滚 SOP。
- **交付物**：详细设计说明书、契约 Schema、新旧接口映射表、切流与回滚方案。
- **验收门禁**：甲方完成方案评审并书面确认（重点核对第 12 节评审项）。

### 阶段 2：Java 工程底座与低风险模块（第 2~3 周）
- **具体步骤**：
  1. 初始化 Spring Boot 3.4 + Java 21 工程、Dockerfile、配置模板（与现有 `.env` 对齐）及 Docker Compose 编排条目。
  2. 接入 Flyway（纳管 `V1__baseline.sql`、`V2__migration_enhancements.sql` 加 `prompt_tokens`/`completion_tokens` 等可选字段）、统一异常处理、MDC `trace_id` 过滤器与健康检查接口。
  3. 迁移 **低风险只读/认证模块**：`/health/**` → `/subjects` → `identity`（Argon2id 密码校验、SHA-256 Session、CSRF、Redis 5 分钟 8 次失败限流）→ `agent-logs`（只读）。
  4. 编写 **Java ↔ Python 契约测试**（WireMock/Schema 校验）验证任务/结果序列化与 HMAC 签名。
- **交付物**：可独立构建部署的 `edu-rag-server` 镜像、底座代码、契约测试与单元测试。
- **验收门禁**：使用现有已改密账号可直接在 Java 端登录、改密、登出及查学科；越权与 CSRF 用例 100% 通过；切回 FastAPI 无任何数据异常。

### 阶段 3：核心业务域迁移（第 4~7 周）
按“**低耦合 → 高耦合**”顺序分 4 个子里程碑，**每完成一个域即做一次模块级验收与单一写入方切换**：
1. **W4 · 用户与管理后台**（`users`、`admin/subjects`、`log-exports`、`metrics`）：含邀请码、教师注册审核、批量账号导入与操作审计日志。
2. **W5 · 教师接管域**（`handoffs`）：列表按教师任教学科过滤、认领/租约超时自动释放（Spring `@Scheduled` 替代旧 `reconciler`）、释放、取消、回复与解决。
3. **W6 · 会话、消息、SSE 与任务协调**（`sessions`、`generations`、`messages/feedback`、`events`）：
   - 实现 Redis Pub/Sub SSE 推送 + `Last-Event-ID` 补帧；
   - 实现 Outbox 定时派送、结果消费者（`revision` + `execution_token` + 引用哈希校验）、取消/超时 Reconciler 与有限重试。
4. **W7 · 教材知识库管理**（`admin/knowledge/**`）：上传落 MinIO、创建解析任务派送 `kb-tasks`、接收分片入库 `kb_chunks`、预览审核、发布/下架/回滚原子指针切换。
- **交付物**：全量 Java 业务接口、OpenAPI 3 文档、各模块单元测试与集成测试。
- **验收门禁**：核心用户旅程端到端（学生提问/追问/引用/取消/重试/转接 → 教师认领/回复/解决 → 管理员上传/发布/回滚教材）在 Java 栈上 100% 通过；无双写。

### 阶段 4：Python Agent 服务瘦身与全链路验证（第 7~8 周）
- **具体步骤**：
  1. 在 Python 侧新建/收敛为内部服务入口（`agent_service/`）：保留 LangGraph、`prompts`、`llm_model`、`retrieval`、`vectors`、`textbook`、`agent_trace`；**移除对业务表（`users`/`sessions`/`messages`/`handoffs`/`kb_*`）的直接 SQL 写入和 MySQL 凭证**。
  2. 对接 `qa:v1:stream:agent-tasks` 与 `kb-tasks` 消费者，实现幂等执行、取消响应与结果/轨迹回传。
  3. 执行四类验证：
     - **接口与权限回归**：全量 REST/SSE、越权拦截、CSRF、幂等重放；
     - **混沌/故障恢复测试**：执行中杀掉 Python Worker、杀掉 Java 服务、触发取消与清空会话，验证无卡死在 `running`、无迟到结果污染；
     - **压测报告**：按甲方确认模型测试问答、SSE 并发、管理端列表、排队耗时与 MySQL/Redis/Milvus 资源水位；
     - **AI 固定评测**：对比迁移前基线，输出解析率、引用有效率、任务成功率、审核失败率及学科人员抽检结果。
- **交付物**：瘦身后 Python 镜像、全链路测试报告、压测报告、安全检查与 AI 评测对比报告。
- **验收门禁**：重复提交 0 重复消息、迟到结果 0 污染、服务重启任务可自愈、AI 评测不低于迁移前基线。

### 阶段 5：统一入口灰度切流、数据对账与旧路由退役（第 9~10 周）
- **具体步骤**：
  1. 部署统一 Nginx 入口，按路由分批切换（严格遵守**每个业务域任一时刻仅一个权威写入方**）：
     - Batch 1：只读路由（`/health/**`、`/subjects`、`/admin/agent-logs/**`）观察 24h；
     - Batch 2：认证与账号管理（`/auth/**`、`/me/**`、`/admin/users/**`）；
     - Batch 3：教师任务（`/handoffs/**`）；
     - Batch 4：问答主链路与 SSE（`/sessions/**`、`/generations/**`、`/messages/**`、`/events`）；
     - Batch 5：教材管理（`/admin/knowledge/**`）。
  2. 执行新旧数据对账（用户/角色/教师学科绑定数量、会话/消息数量及最新 `seq`、教材 `active` 版本与 Milvus `chunk_id` 一致性）。
  3. 稳定运行 **1~2 周**且确认无旧路由流量后，下线退役 FastAPI 对外业务路由与旧 Compose 服务，归档回滚分支。
- **交付物**：切流记录、对账证据、最终部署/监控/备份恢复/故障排查手册、遗留问题清单。
- **验收门禁**：满足需求文档第 10 节全部验收标准。

---

## 6. 回滚方案与风险控制

### 6.1 快速回滚机制
- **回滚触发条件**：核心登录/提问接口错误率 > 1%、出现数据不一致/迟到覆盖、SSE 大面积断连、P95 延迟较基线恶化 > 50% 且 15 分钟内无法定位。
- **回滚操作**（目标 **≤ 5 分钟**恢复）：
  1. 停止当前切换批次的新写入；
  2. Nginx 配置切换回对应上游（FastAPI 旧路由），`nginx -s reload`；
  3. 如涉及 Flyway 增量字段，**保持增量列向后兼容（仅新增可空列，不删改旧列）**，避免破坏性回滚 DDL；
  4. 对切换窗口内的在途任务执行 `reconciler` 状态核对。

### 6.2 Top 6 风险与应对

| 风险 | 影响 | 缓解措施 |
| --- | --- | --- |
| Argon2id 哈希参数与 Java 不兼容 | 老用户无法登录 | 阶段 2 用真实 `users.password_hash` 样本做单测验证 |
| 迁移前 `schema.sql` 与真实库不一致 | Flyway 失败或漏字段 | 阶段 0 直接从真实 MySQL `mysqldump --no-data` 导基线 |
| Java 与 Python 无协调双写 | 会话/任务状态撕裂 | 切流期按业务域严格互斥，阶段 4 起移除 Python MySQL 凭证 |
| 取消/超时并发导致迟到覆盖 | 回答错位写入新会话 | 严格执行 `revision` + `active_generation_id` + `execution_token` 三重行锁校验 |
| `kb-worker` 教材上传占用大内存/阻塞 | 上传失败或影响 API | 原文件直落 MinIO，解析严格异步队列执行，保留旧版本直到审核发布 |
| AI 质量在契约改造中隐性退化 | 答非所问或引用丢失 | 冻结 30~50 条固定评测集，契约改造前后做逐题回归对比 |

---

## 7. 交付物与甲方评审自检清单

| 需求文档要求 | 对应交付物 / 章节 |
| --- | --- |
| 总体架构与详细设计 | 本文第 1、2、3 节 + 阶段 1 细化设计文档 |
| Java/Python 接口规范与 Schema | `AgentTaskRequest v1` / `AgentTaskResult v1` / `KbIngestTask v1` + OpenAPI 3 |
| 数据库迁移与回滚脚本 | Flyway `V1__baseline.sql`、`V2__...sql` + 只增不删兼容策略 |
| 双端独立镜像与编排 | `backend-java/Dockerfile` + 瘦身后 `prototype/api/Dockerfile` + `compose.yaml` |
| 测试与质量报告 | Java 单测/集成测试、契约测试、压测报告、AI 固定评测报告、安全检查结果 |
| 运维与切换文档 | 部署/配置/告警/备份恢复/故障排查手册 + 切流对账记录与遗留清单 |
| 评审重点：职责清晰、零双写、可观测、控复杂度 | 本文第 1.1、2.2、3.4、4.1、6.2 节已全部闭环响应 |
