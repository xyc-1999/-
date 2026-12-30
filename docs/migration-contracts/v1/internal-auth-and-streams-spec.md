# 内部服务鉴权与 Redis Streams 传输规范（v1.0）

> **关联契约**：[agent-task-request.schema.json](agent-task-request.schema.json) · [agent-task-result.schema.json](agent-task-result.schema.json) · [kb-ingest-task.schema.json](kb-ingest-task.schema.json) · [kb-ingest-result.schema.json](kb-ingest-result.schema.json) · [internal-agent-openapi.json](internal-agent-openapi.json)

---

## 一、内部 HTTP 服务间认证（HMAC-SHA256）

所有 Java → Python 内部控制面请求（`/internal/v1/**`，除存活探针 `/health/live` 外）均须携带以下请求头，且端口 `:8910` 仅绑定 Docker 内部网络，禁止映射到宿主机或公网。

| 请求头 | 说明 |
| --- | --- |
| `X-Service-Id` | 固定为 `edu-rag-java`（未来扩展多调用方时按白名单映射密钥） |
| `X-Timestamp` | UTC Unix 秒级时间戳（10 位数字），接收端校验 `abs(now - ts) <= 60` |
| `X-Nonce` | 16~64 位随机串，接收端在 Redis 执行 `SET qa:v1:nonce:{service}:{nonce} 1 NX EX 120`，冲突返回 `401` |
| `X-Trace-Id` | 端到端链路追踪 ID，与 `trace_id` 一致 |
| `X-Signature` | 小写 64 位十六进制 HMAC-SHA256 摘要 |

### 规范签名串构造方法

```text
canonical = UPPER(METHOD) + "\n"
          + PATH_WITH_QUERY + "\n"
          + X-Timestamp + "\n"
          + X-Nonce + "\n"
          + LOWER(SHA256_HEX(RAW_BODY_BYTES))

signature = LOWER(HMAC_SHA256_HEX(ACTIVE_SECRET, canonical))
```

- 空请求体（如 `GET`）的 `RAW_BODY_BYTES` 为空字节串 `b""`，其 SHA-256 摘要为 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。
- 校验必须使用常量时间比较（Python `hmac.compare_digest` / Java `MessageDigest.isEqual`）。
- **双密钥无缝轮换**：服务端环境变量同时配置 `INTERNAL_AUTH_ACTIVE_SECRET` 与可选的 `INTERNAL_AUTH_PREVIOUS_SECRET`。验签时先匹配 `ACTIVE`，失败再匹配 `PREVIOUS`，轮换窗口（建议 24h）完成后移除 `PREVIOUS`。

---

## 二、Redis Streams 通道拓扑与可靠性规范

所有键均统一使用前缀 `qa:v1:`（与旧版 `qa:demo:v1:` 物理隔离，防止灰度切流期串消费）。

| Stream 名称 | 方向 | Consumer Group | 用途 | 死信队列（DLQ） |
| --- | --- | --- | --- | --- |
| `qa:v1:stream:agent-tasks` | Java → Python | `agent-workers-v1` | 派送 `AgentTaskRequest` 问答任务 | `qa:v1:stream:agent-tasks:dead` |
| `qa:v1:stream:agent-results` | Python → Java | `java-result-consumers-v1` | 回传 `AgentTaskResult` 终态结果与进度事件 | `qa:v1:stream:agent-results:dead` |
| `qa:v1:stream:kb-tasks` | Java → Python | `kb-workers-v1` | 派送 `KbIngestTask` 教材解析与向量构建任务 | `qa:v1:stream:kb-tasks:dead` |
| `qa:v1:stream:kb-results` | Python → Java | `java-kb-consumers-v1` | 回传 `KbIngestResult` 分片清单与索引构建结果 | `qa:v1:stream:kb-results:dead` |

### Stream Entry 外层信封字段

每条 Stream 消息统一采用扁平字段包装 JSON 载荷，便于快速过滤、签名核验与毒丸隔离：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `schema_version` | string | 固定 `"1.0"` |
| `msg_type` | string | `agent_task` / `agent_result` / `agent_progress` / `kb_task` / `kb_result` |
| `id` | string | 对应 `task_id` 或 `job_id` |
| `token` | string | 对应 `execution_token` |
| `trace_id` | string | 链路追踪 ID |
| `ts` | string | UTC Unix 秒级时间戳 |
| `payload` | string | 符合对应 JSON Schema 的 UTF-8 JSON 字符串 |
| `sig` | string | `HMAC_SHA256_HEX(ACTIVE_SECRET, schema_version + "\n" + msg_type + "\n" + id + "\n" + token + "\n" + ts + "\n" + SHA256_HEX(payload))` |

> **单消息体积上限**：单条 `payload` 建议 **≤ 64 KB**。大型 PDF 教材解析产生数百个分片时，Python 必须设置 `chunks_delivery_mode="object_uri"`，将分片数组写入 MinIO（`s3://edu-rag-kb/manifests/{job_id}/{epoch}.json`），消息体仅传 URI 与 SHA-256 哈希。

### 进度事件信封（`msg_type="agent_progress"`）
Python 在执行期间可向 `qa:v1:stream:agent-results` 发送轻量进度帧（不代表终态）：

```json
{"task_id":"gen_...","execution_token":"tok_...","trace_id":"tr_...","session_id":"ses_...","revision":3,"stage":"retrieving"}
```

对外 `stage` 枚举仅允许：`understanding` / `retrieving` / `drafting` / `reviewing`，**严禁透传 LangGraph 私有节点名**。Java 将其转换为对前端兼容的 `agent.status` SSE 事件并通过 Redis Pub/Sub 推送。

---

## 三、幂等、接管与毒丸处理规则

1. **消费端幂等**：
   - Python Worker 收到 `agent_task` 时，先在 Redis 执行 `SET qa:v1:exec:{task_id}:{execution_token} running NX EX 300`。若已存在且为 `done`，直接 ACK 跳过（或重发已缓存结果）；若正在运行，等待超时后由 `XAUTOCLAIM` 接管。
   - Java Consumer 收到 `agent_result` 时，先在 MySQL 行锁校验 `sessions.active_generation_id == task_id` 且 `task_jobs.token == execution_token` 且 `sessions.revision == revision`。已终态或不匹配则记 `stale_execution` 指标并直接 ACK。
2. **`XAUTOCLAIM` 超时接管**：
   - 问答任务：`STREAM_RECLAIM_IDLE_MS = 90000`（90 秒）。
   - 教材任务：`KB_RECLAIM_IDLE_MS = 180000`（180 秒，适配 MinerU 大 PDF 解析）。
3. **毒丸消息（Poison Pill）隔离**：
   - JSON 解析失败、Schema 校验不通过或 `sig` 验签失败的消息，不得无限重试阻塞队列。
   - 直接写入对应 `:dead` Stream（附带 `entry_id`、`error_reason`、`received_at`），并立即对原消息执行 `XACK` + 触发告警。
4. **取消联动**：
   - Java 取消/清空会话时，先在 MySQL 原子递增 `revision` 并置 `cancelled`，随后异步调用 `POST /internal/v1/tasks/{task_id}/cancel` 提前中止 Python 协程以节省模型 Token；即使内部 HTTP 调用失败，因 `execution_token` 与 `revision` 已失效，迟到结果仍会被 100% 丢弃。
5. **Redis ACL 最小权限建议（生产环境）**：
   - `edu-rag-java`：读写全部业务/任务/PubSub 前缀。
   - `edu-rag-python`：仅允许读取 `agent-tasks`/`kb-tasks`，写入 `agent-results`/`kb-results`/对应 `:dead`，以及读写 `qa:v1:nonce:*` 与 `qa:v1:exec:*`。
