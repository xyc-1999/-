# 数据归属、全量接口映射与状态机设计（v1.0）

> **关联需求**：[知问学堂后端Java化改造需求说明.md](../../知问学堂后端Java化改造需求说明.md) 第 5、6、7、9 节  
> **数据基线**：[mysql_schema_actual.sql](../../migration-baseline/mysql_schema_actual.sql)（36 张表）· [openapi_baseline.json](../../migration-baseline/openapi_baseline.json)（60 个接口 / 52 个路径）  
> **核心红线**：迁移完成后，**Java 是全部 36 张 MySQL 表的唯一权威写入方**；Python Agent 服务彻底移除 MySQL 连接凭证，禁止无协调双写。

---

## 一、全量 60 个 HTTP 接口一对一迁移映射表

除登录/注册/公开学科/健康检查外，所有非 `GET`/`HEAD`/`OPTIONS` 写请求均须携带 `X-CSRF-Token`；标明 `✅` 的接口还须携带 `Idempotency-Key`。

| # | Method | 路径 | 原 FastAPI 文件 | 目标 Java 模块 | 权限角色 | CSRF | 幂等键 | 切流批次 |
| :---: | :---: | --- | --- | --- | --- | :---: | :---: | :---: |
| 1 | GET | `/api/v1/health/live` | `routes/health.py` | `common.health` | 公开 | — | — | Batch 1 |
| 2 | GET | `/api/v1/health/ready` | `routes/health.py` | `common.health` | 公开 | — | — | Batch 1 |
| 3 | GET | `/api/v1/subjects` | `routes/subjects.py` | `catalog` | 登录用户 | — | — | Batch 1 |
| 4 | GET | `/api/v1/auth/subjects` | `routes/users.py` | `catalog` | 公开 | — | — | Batch 1 |
| 5 | GET | `/api/v1/admin/agent-logs` | `routes/agent_logs.py` | `observability` | `admin` | — | — | Batch 1 |
| 6 | GET | `/api/v1/admin/agent-logs/outcomes/summary` | `routes/agent_logs.py` | `observability` | `admin` | — | — | Batch 1 |
| 7 | GET | `/api/v1/admin/agent-logs/{generation_id}` | `routes/agent_logs.py` | `observability` | `admin` | — | — | Batch 1 |
| 8 | GET | `/api/v1/admin/metrics` | `routes/admin.py` | `observability` | `admin` | — | — | Batch 1 |
| 9 | GET | `/api/v1/admin/user-logs` | `routes/users.py` | `observability` | `admin` | — | — | Batch 1 |
| 10 | POST | `/api/v1/auth/sign-in` | `routes/identity.py` | `identity` | 公开 | — | — | Batch 2 |
| 11 | GET | `/api/v1/me` | `routes/identity.py` | `identity` | 登录用户（含待改密） | — | — | Batch 2 |
| 12 | POST | `/api/v1/auth/change-password` | `routes/identity.py` | `identity` | 登录用户（含待改密） | ✅ | — | Batch 2 |
| 13 | POST | `/api/v1/auth/sign-out` | `routes/identity.py` | `identity` | 登录用户（含待改密） | ✅ | — | Batch 2 |
| 14 | POST | `/api/v1/auth/register/{role}` | `routes/users.py` | `identity` | 公开（Origin 检查） | — | — | Batch 2 |
| 15 | POST | `/api/v1/auth/registration-status` | `routes/users.py` | `identity` | 公开（账密校验） | — | — | Batch 2 |
| 16 | GET | `/api/v1/me/profile` | `routes/users.py` | `identity` | 登录用户 | — | — | Batch 2 |
| 17 | PATCH | `/api/v1/me/profile` | `routes/users.py` | `identity` | 登录用户 | ✅ | — | Batch 2 |
| 18 | GET | `/api/v1/admin/users` | `routes/users.py` | `useradmin` | `admin` | — | — | Batch 2 |
| 19 | POST | `/api/v1/admin/users` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 20 | GET | `/api/v1/admin/users-template` | `routes/users.py` | `useradmin` | `admin` | — | — | Batch 2 |
| 21 | POST | `/api/v1/admin/users/import` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 22 | GET | `/api/v1/admin/users/{user}` | `routes/users.py` | `useradmin` | `admin` | — | — | Batch 2 |
| 23 | PATCH | `/api/v1/admin/users/{user}` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 24 | POST | `/api/v1/admin/users/{user}/{action}` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 25 | GET | `/api/v1/admin/registrations` | `routes/users.py` | `useradmin` | `admin` | — | — | Batch 2 |
| 26 | POST | `/api/v1/admin/registrations/{rid}/{decision}` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 27 | GET | `/api/v1/admin/invitations` | `routes/users.py` | `useradmin` | `admin` | — | — | Batch 2 |
| 28 | POST | `/api/v1/admin/invitations` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 29 | POST | `/api/v1/admin/invitations/{key}/revoke` | `routes/users.py` | `useradmin` | `admin` | ✅ | — | Batch 2 |
| 30 | POST | `/api/v1/admin/subjects` | `routes/admin.py` | `catalog` | `admin` | ✅ | — | Batch 2 |
| 31 | PATCH | `/api/v1/admin/subjects/{id}` | `routes/admin.py` | `catalog` | `admin` | ✅ | — | Batch 2 |
| 32 | POST | `/api/v1/admin/log-exports` | `routes/admin.py` | `observability` | `admin` | ✅ | — | Batch 2 |
| 33 | GET | `/api/v1/admin/log-exports/{id}` | `routes/admin.py` | `observability` | `admin`（本人） | — | — | Batch 2 |
| 34 | GET | `/api/v1/handoffs` | `routes/handoffs.py` | `handoff` | `teacher`（限任教学科） | — | — | Batch 3 |
| 35 | GET | `/api/v1/handoffs/{id}` | `routes/handoffs.py` | `handoff` | `student`（本人）/`teacher`（授权学科） | — | — | Batch 3 |
| 36 | POST | `/api/v1/handoffs/{id}/claim` | `routes/handoffs.py` | `handoff` | `teacher`（授权学科） | ✅ | — | Batch 3 |
| 37 | POST | `/api/v1/handoffs/{id}/release` | `routes/handoffs.py` | `handoff` | `teacher`（认领人） | ✅ | — | Batch 3 |
| 38 | POST | `/api/v1/handoffs/{id}/cancel` | `routes/handoffs.py` | `handoff` | `student`（本人） | ✅ | — | Batch 3 |
| 39 | POST | `/api/v1/handoffs/{id}/replies` | `routes/handoffs.py` | `handoff` | `teacher`（认领人） | ✅ | ✅ | Batch 3 |
| 40 | POST | `/api/v1/handoffs/{id}/resolve` | `routes/handoffs.py` | `handoff` | `teacher`（认领人） | ✅ | — | Batch 3 |
| 41 | GET | `/api/v1/sessions` | `routes/sessions.py` | `qa` | `student`（本人） | — | — | Batch 4 |
| 42 | POST | `/api/v1/sessions` | `routes/sessions.py` | `qa` | `student` | ✅ | — | Batch 4 |
| 43 | PATCH | `/api/v1/sessions/{id}` | `routes/sessions.py` | `qa` | `student`（本人） | ✅ | — | Batch 4 |
| 44 | DELETE | `/api/v1/sessions/{id}` | `routes/sessions.py` | `qa` | `student`（本人） | ✅ | — | Batch 4 |
| 45 | POST | `/api/v1/sessions/{id}/clear` | `routes/sessions.py` | `qa` | `student`（本人） | ✅ | — | Batch 4 |
| 46 | GET | `/api/v1/sessions/{id}/messages` | `routes/sessions.py` | `qa` | `student`（本人） | — | — | Batch 4 |
| 47 | POST | `/api/v1/sessions/{id}/messages` | `routes/sessions.py` | `qa` | `student`（人工接管中） | ✅ | — | Batch 4 |
| 48 | POST | `/api/v1/sessions/{id}/generations` | `routes/sessions.py` | `qa` | `student`（本人） | ✅ | ✅ | Batch 4 |
| 49 | POST | `/api/v1/sessions/{id}/handoffs` | `routes/sessions.py` | `qa` | `student`（本人） | ✅ | ✅ | Batch 4 |
| 50 | GET | `/api/v1/generations/{id}` | `routes/generations.py` | `qa` | `student`（本人） | — | — | Batch 4 |
| 51 | POST | `/api/v1/generations/{id}/cancel` | `routes/generations.py` | `qa` | `student`（本人） | ✅ | — | Batch 4 |
| 52 | POST | `/api/v1/generations/{id}/retry` | `routes/generations.py` | `generations`→`qa` | `student`（本人） | ✅ | ✅ | Batch 4 |
| 53 | PUT | `/api/v1/messages/{id}/feedback` | `routes/messages.py` | `qa` | `student`（本人） | ✅ | — | Batch 4 |
| 54 | GET | `/api/v1/events` | `routes/events.py` | `realtime` | 登录用户（本人，支持 `Last-Event-ID`） | — | — | Batch 4 |
| 55 | GET | `/api/v1/admin/knowledge/documents` | `routes/admin.py` | `knowledge` | `admin` | — | — | Batch 5 |
| 56 | POST | `/api/v1/admin/knowledge/documents` | `routes/admin.py` | `knowledge` | `admin` | ✅ | — | Batch 5 |
| 57 | GET | `/api/v1/admin/knowledge/jobs/{id}` | `routes/admin.py` | `knowledge` | `admin` | — | — | Batch 5 |
| 58 | POST | `/api/v1/admin/knowledge/documents/{id}/publish` | `routes/admin.py` | `knowledge` | `admin` | ✅ | — | Batch 5 |
| 59 | POST | `/api/v1/admin/knowledge/documents/{id}/unpublish` | `routes/admin.py` | `knowledge` | `admin` | ✅ | — | Batch 5 |
| 60 | POST | `/api/v1/admin/knowledge/documents/{id}/rollback` | `routes/admin.py` | `knowledge` | `admin` | ✅ | — | Batch 5 |

> **说明**：`POST /api/v1/sessions`、`PATCH /api/v1/sessions/{id}`、`POST /api/v1/sessions/{id}/generations` 将同步解除 `subject_ids max_length=3` 的硬编码上限。

---

## 二、全量 36 张 MySQL 表与外部存储读写责任矩阵

| # | 表 / 存储名称 | 责任域 | Java 权限 | Python 权限（阶段 4 后） | 说明 / 遗留处置 |
| :---: | --- | --- | :---: | :---: | --- |
| 1 | `users` | 身份认证 | 读写（唯一） | 无 | 含 `password.py` 动态扩展列（`username` 等），以 `mysql_schema_actual.sql` 为准 |
| 2 | `account_sessions` | 身份认证 | 读写（唯一） | 无 | 存 SHA-256 会话令牌摘要与 CSRF |
| 3 | `identities` | 历史兼容 | 只读/归档 | 无 | `account_sessions` 建表模板，保留避免旧脚本报错，二期评估清理 |
| 4 | `user_profiles` | 用户资料 | 读写（唯一） | 无 | 后续可扩展学段/年级/教材版本字段 |
| 5 | `registration_requests` | 用户审核 | 读写（唯一） | 无 | 教师/学生注册审批记录 |
| 6 | `invitation_codes` | 邀请码 | 读写（唯一） | 无 | 存邀请码哈希与配额 |
| 7 | `subjects` | 学科目录 | 读写（唯一） | 无 | 有效学科范围唯一来源 |
| 8 | `teacher_subjects` | 权限授权 | 读写（唯一） | 无 | 教师任教学科权限边界 |
| 9 | `user_operation_logs` | 用户审计 | 读写（唯一） | 无 | 账号/角色/审批操作审计 |
| 10 | `sessions` | 会话状态 | 读写（唯一） | 无 | 含 `revision`、`active_generation_id`、`active_handoff_id`、`clarifications` |
| 11 | `messages` | 会话消息 | 读写（唯一） | 无 | `(session_id, seq)` 唯一约束，历史经任务载荷传给 Python |
| 12 | `answer_kinds` | 答案元数据 | 读写（唯一） | 无 | `textbook` / `general` / `clarify` / `greeting` |
| 13 | `answer_modes` | 答案元数据 | 读写（唯一） | 无 | `mock` / `openai_compatible` |
| 14 | `feedback` | 用户反馈 | 读写（唯一） | 无 | 点赞/点踩与原因，供后续评测回流 |
| 15 | `audit_log` | 业务审计 | 读写（唯一） | 无 | 会话清空、学科变更、导出等审计 |
| 16 | `generations` | 任务状态 | 读写（唯一） | 无 | 与 `task_id` 一一对应 |
| 17 | `task_jobs` | 任务租约 | 读写（唯一） | 无 | 含 `version`、`attempt`、`token`、`lease_until` |
| 18 | `outbox_events` | 可靠投递 | 读写（唯一） | 无 | Java Outbox Dispatcher 扫描派送至 Redis Streams |
| 19 | `dispatch_leases` | 派送协调 | 读写（唯一） | 无 | 多实例 Dispatcher 互斥租约 |
| 20 | `job_schedule` | 延迟重试 | 读写（唯一） | 无 | 存储退避 `next_run_at` |
| 21 | `dead_jobs` | 死信记录 | 读写（唯一） | 无 | 终态失败任务与原因码 |
| 22 | `idempotency_records` | 接口幂等 | 读写（唯一） | 无 | `(actor, operation, key_hash)` 唯一键与请求指纹 |
| 23 | `handoffs` | 教师接管 | 读写（唯一） | 无 | Python 仅返回 `suggested_action=handoff`，由 Java 建单 |
| 24 | `handoff_context` | 教师接管 | 读写（唯一） | 无 | 记录触发消息、来源与引用摘要 |
| 25 | `handoff_claims` | 教师认领 | 读写（唯一） | 无 | Java `@Scheduled` 定时释放过期认领 |
| 26 | `events` | 实时事件 | 读写（唯一） | 无 | 持久化事件供 SSE `Last-Event-ID` 断线补帧 |
| 27 | `export_jobs` | 日志导出 | 读写（唯一） | 无 | 导出任务元数据 |
| 28 | `export_files` | 日志导出 | 读写（唯一） | 无 | 临时 CSV 文件内容与过期时间 |
| 29 | `agent_execution_logs` | 执行追踪 | 读写（唯一） | 无（随结果回传） | Java 接收 `trace_events` 后批量落库，关联 `task_id` + `trace_id` |
| 30 | `kb_books` | 教材目录 | 读写（唯一） | 无 | 维护 `latest`、`active`、`revision` 原子指针 |
| 31 | `knowledge_ingest_jobs` | 入库任务 | 读写（唯一） | 无（随结果回传） | Java 维护状态与发布版本 |
| 32 | `kb_originals` | 历史原文件 | 只读（历史） | 无 | 历史 `longblob` 保留兼容；**新上传原文件存 MinIO** |
| 33 | `kb_outbox` | 教材投递 | 读写（唯一） | 无 | Java 派送至 `qa:v1:stream:kb-tasks` |
| 34 | `kb_chunks` | 教材分片 | 读写（唯一） | 无（随结果回传） | Java 接收 `inline` 或从 MinIO 读取 `object_uri` 清单后入库 |
| 35 | `kb_publications` | 发布审计 | 读写（唯一） | 无 | 记录发布、下架、回滚操作历史 |
| 36 | `knowledge_documents` | 历史种子 | 只读/归档 | 无 | Mock 模式示例文档种子表，真实模式不参与 |
| — | **Milvus Collection** | 向量索引 | 只读核验（可选） | **读写（仅 Worker）** | 仅检索 Java 传入的 `published_versions` 列表 |
| — | **Redis 7.4** | 传输/缓存 | 读写 | 受限读写（ACL） | 隔离前缀 `qa:v1:`；Streams + Pub/Sub + 登录限流 + Nonce |
| — | **MinIO (`edu-rag-kb`)** | 对象存储 | 读写（上传原文件/读分片清单） | 读原文件 / 写分片清单 | 复用 Milvus 栈既有 MinIO 实例，零新增组件 |

---

## 三、Flyway 数据库无损纳管策略

1. **`V1__baseline.sql`（基线脚本）**
   - 直接基于阶段 0 导出的 [mysql_schema_actual.sql](../../migration-baseline/mysql_schema_actual.sql) 清理 `AUTO_INCREMENT` 计数与导出注释生成；
   - 统一时间戳默认值为 `UTC_TIMESTAMP(6)`（消除旧 `knowledge.py` 中 `NOW(6)` 与 `UTC_TIMESTAMP(6)` 混用隐患）；
   - 现网已有库配置：`spring.flyway.baseline-on-migrate=true`、`spring.flyway.baseline-version=1`、`spring.flyway.validate-on-migrate=true`。
2. **`V2__migration_enhancements.sql`（向后兼容增量，只增不删）**
   - `agent_execution_logs` 新增可空列：`trace_id VARCHAR(64)`、`prompt_tokens INT`、`completion_tokens INT`、`chat_model VARCHAR(128)`、`verifier_model VARCHAR(128)`，并新增索引 `idx_trace(trace_id)`。
   - `knowledge_ingest_jobs` 新增可空列：`object_key VARCHAR(512)`、`chunks_manifest_key VARCHAR(512)`、`execution_token VARCHAR(64)`、`warning_count INT DEFAULT 0`。
   - `generations` 新增可空列：`trace_id VARCHAR(64)`、`route_meta JSON`，并新增索引 `idx_gen_trace(trace_id)`。
   - **回滚友好原则**：V2 绝不执行 `DROP` / `MODIFY` / `RENAME` 旧列，确保灰度回滚至 FastAPI 时旧代码仍可 100% 正常运行。

---

## 四、四大核心状态机合法转换表

### 4.1 生成任务状态机（`generations.status` / `task_jobs.state`）

| 当前状态 | 触发事件 | 校验条件 | 目标状态 | 副作用 |
| --- | --- | --- | --- | --- |
| — | 学生提问 / 重试 | `active_generation_id IS NULL` 且 `active_handoff_id IS NULL` 且 `revision` 匹配 | `queued` / `ready` | 写 `outbox_events`，置 `sessions.active_generation_id`，发 `generation.queued` |
| `queued` | Dispatcher 派送 | 租约获取成功且未超 `queue_deadline` | `running` / `running` | 生成新 `execution_token`，发 `generation.started` |
| `queued` | 排队超时 | `UTC_TIMESTAMP(6) > queue_deadline` | `failed` / `failed` | 释放 `active_generation_id`，`reason_code=queue_timeout`，写 `dead_jobs` |
| `queued` / `running` / `retry_wait` | 取消 / 清空会话 | 学生本人发起 | `cancelled` / `cancelled` | 递增 `revision`（清空时），释放 `active_generation_id`，异步调内部 cancel 接口 |
| `running` | 收到 `AgentTaskResult(completed)` | `revision` + `active_generation_id` + `execution_token` + 引用哈希均通过 | `completed` / `completed` | 写 `messages`/`answer_kinds`/`agent_execution_logs`，Pub/Sub 推 `message.delta` + `message.completed` |
| `running` | 收到 `AgentTaskResult(handed_off)` | 同上三重校验通过 | `handed_off` / `handed_off` | 原子创建 `handoffs` + `handoff_context`，置 `sessions.state='human_pending'` |
| `running` | 收到 `retry_later` 或租约过期 | `attempt < max_attempts` 且未超 `deadline_utc` | `retry_wait` / `ready` | 写入 `job_schedule`（退避 2s/8s + 抖动），写新版本 `outbox_events` |
| `running` / `retry_wait` | 不可重试失败 / 超次数 / 总超时 | 不满足重试条件 | `failed` / `failed` | 写 `dead_jobs`，释放 `active_generation_id`，推 `generation.failed` |

非法转移（如终态再次收到 `completed`、`token` 不匹配）**一律拒绝写入**，记 `stale_execution` 日志并返回 ACK。

### 4.2 会话生命周期（`sessions.state`）
- `active`（正常 AI 答疑）↔ `human_pending`（转人工待领取）→ `human_assigned`（教师处理中）→ `active`（教师标解决或学生取消转接）；
- 任一非删除状态 → `deleted`（逻辑删除，`revision+1` 并联动取消在途生成与转接）；
- **互斥约束**：同一会话 `active_generation_id` 与 `active_handoff_id` 不得同时非空。

### 4.3 教师转接工单（`handoffs.status`）
- `pending` → `assigned`（教师 `claim`，并发行锁仅 1 人成功）
- `assigned` → `pending`（认领教师首次回复前 `release`，或 `handoff_claims.expires_at` 过期由 Java `@Scheduled` 释放）
- `assigned` → `assigned`（认领教师 `replies`，标记 `replied=true`）
- `pending` / `assigned` → `cancelled`（学生 `cancel` 或清空会话）
- `assigned` → `resolved`（认领教师 `resolve`，清空 `sessions.active_handoff_id` 恢复 `active`）

### 4.4 教材入库与版本状态（`knowledge_ingest_jobs.status`）
- `queued` → `running` → `index_ready`（待审核）→ `published`（发布并原子切换 `kb_books.active`、`revision+1`）→ `unpublished`（下架或被新版替换）
- `running` → `queued`（瞬时 Embedding/网络错误且未超重试次数）或 `failed`（解析/不可恢复错误）
- `unpublished`（曾发布过的历史版本）→ `published`（带当前 `revision` 校验的原子 `rollback`）

---

## 五、三条关键并发/异常时序图

### 时序 1：取消/清空会话与 Python 迟到结果并发回传

```mermaid
sequenceDiagram
    participant U as 学生 (Vue)
    participant J as Java Backend
    participant DB as MySQL
    participant P as Python Agent Worker

    P->>P: 执行旧任务 (rev=3, token=T1)
    U->>J: POST /sessions/{id}/clear
    J->>DB: BEGIN; SELECT session FOR UPDATE
    J->>DB: UPDATE sessions SET revision=4, active_generation_id=NULL
    J->>DB: UPDATE generations/task_jobs SET status='cancelled', token=NULL
    J->>DB: COMMIT
    J--)P: 异步 POST /internal/v1/tasks/{id}/cancel (T1)
    P->>J: Stream 回传旧结果 (rev=3, token=T1)
    J->>DB: BEGIN; SELECT session/job FOR UPDATE
    Note over J,DB: 校验失败: rev(3)!=4 或 token 已失效
    J->>DB: COMMIT (不写入消息/状态)
    J->>J: 记录 stale_execution 指标并 XACK 丢弃
```

### 时序 2：Python Worker 崩溃 / 租约超时自愈

```mermaid
sequenceDiagram
    participant R as Java Reconciler
    participant DB as MySQL
    participant S as Redis Stream (agent-tasks)
    participant P2 as Python Worker (另一实例)

    Note over R,DB: 原 Worker 崩溃，lease_until 已过期
    R->>DB: 扫描 running 且 lease_until < UTC_TIMESTAMP(6)
    R->>DB: FOR UPDATE 检查 attempt < max_attempts 且未超 deadline
    R->>DB: version+1, state='ready', token=NULL, 写 job_schedule(+2s) 与 outbox_events
    R->>DB: COMMIT 并推送 generation.retry_wait SSE
    Note over S,P2: 到期后重新派送新 version
    S->>P2: 消费新任务（新 execution_token=T2）
    P2->>S: 回传 agent-results (T2)
```

### 时序 3：生成期间教材被下架/替换（防脏引用）

```mermaid
sequenceDiagram
    participant P as Python Agent Worker
    participant A as 管理员 (Java)
    participant DB as MySQL
    participant J as Java Result Consumer

    P->>P: 基于 doc_01 (rev=1, hash=H1) 生成教材草稿
    A->>DB: 发布新版 doc_01 (active=job_02, rev=2) 或下架
    P->>J: 回传 completed + citations(doc_01, rev=1, hash=H1)
    J->>DB: BEGIN; FOR SHARE 校验 kb_books.active/revision 与 kb_chunks.content_hash
    Note over J,DB: 校验不通过：版本已变化或已下架
    J->>DB: 拦截发布，转为 handed_off (reason=insufficient_evidence)
    J->>DB: COMMIT 并通知前端
```
