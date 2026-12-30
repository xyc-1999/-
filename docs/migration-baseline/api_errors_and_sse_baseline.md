# 接口错误码与 SSE 事件基线清单（阶段 0 冻结）

> **冻结日期**：2026-12-24  
> **来源代码基线**：Git Tag `pre-java-migration-v1`（commit `89ffa7a`）  
> **配套 OpenAPI 快照**：[openapi_baseline.json](openapi_baseline.json)

---

## 一、统一错误响应结构

来自 `prototype/api/app/main.py`：

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "错误描述",
    "request_id": "32位十六进制UUID",
    "retryable": false
  }
}
```
注：仅 HTTP `503` 时 `retryable=true`。

---

## 二、全量错误码枚举（48 项）

| HTTP 状态码 | 错误码 (`error.code`) | 来源模块 | 说明 |
| :---: | --- | --- | --- |
| 400 | `INVALID_CURRENT_PASSWORD` | `routes/identity.py` | 修改密码时原密码错误 |
| 400 | `INVALID_LOGIN` | `routes/users.py` | 注册状态查询账号或密码无效 |
| 401 | `INVALID_LOGIN` | `routes/identity.py` | 登录账号或密码错误 |
| 401 | `UNAUTHENTICATED` | `auth/session.py`, `routes/identity.py` | 未登录或会话已过期/注销 |
| 403 | `CROSS_SITE` | `routes/identity.py`, `routes/users.py` | 跨域来源检查不通过 |
| 403 | `CSRF_INVALID` | `auth/session.py` | 写请求缺少或错误 `X-CSRF-Token` |
| 403 | `FORBIDDEN` | `auth/session.py`, `routes/handoffs.py`, `routes/users.py` | 角色越权或教师未授权该学科 |
| 403 | `PASSWORD_CHANGE_REQUIRED` | `auth/session.py` | 首次登录未改密前禁止访问业务接口 |
| 404 | `DOCUMENT_NOT_FOUND` | `routes/admin.py` | 教材文档不存在 |
| 404 | `EXPORT_NOT_FOUND` | `routes/admin.py` | 日志导出文件不存在或已过期 |
| 404 | `GENERATION_NOT_FOUND` | `routes/generations.py` | 生成任务不存在或非本人会话 |
| 404 | `HANDOFF_NOT_FOUND` | `routes/handoffs.py` | 教师转接任务不存在 |
| 404 | `JOB_NOT_FOUND` | `routes/admin.py` | 教材入库任务不存在 |
| 404 | `MESSAGE_NOT_FOUND` | `routes/messages.py` | 消息不存在 |
| 404 | `SESSION_NOT_FOUND` | `services/domain.py` | 会话不存在或已删除 |
| 404 | `SUBJECT_NOT_FOUND` | `routes/admin.py` | 学科不存在 |
| 409 | `ALREADY_CLAIMED` | `routes/handoffs.py` | 教师任务已被其他教师领取 |
| 409 | `CONFLICT` | `main.py` | 数据库唯一索引/完整性冲突 |
| 409 | `DUPLICATE_DOCUMENT` | `routes/admin.py` | 同维度下重复上传相同文件 |
| 409 | `GENERATION_IN_PROGRESS` | `services/domain.py` | 当前会话已有进行中的生成任务 |
| 409 | `HANDOFF_CLOSED` | `routes/handoffs.py` | 转接任务已关闭 |
| 409 | `IDEMPOTENCY_CONFLICT` | `services/domain.py` | 相同 `Idempotency-Key` 但请求体指纹不同 |
| 409 | `INDEX_NOT_READY` | `routes/admin.py` | 教材索引未就绪或构建版本不匹配 |
| 409 | `INVALID_TRANSITION` | `routes/handoffs.py` | 教师任务状态流转非法 |
| 409 | `MILVUS_DISABLED` | `routes/admin.py` | 未启用真实 Milvus 检索时禁止上传教材 |
| 409 | `RETRY_CONFLICT` | `routes/generations.py` | 仅 `failed`/`cancelled` 且同版本任务可重试 |
| 409 | `REVISION_CONFLICT` | `routes/handoffs.py`, `routes/sessions.py` | `expected_revision` 与当前会话版本不一致 |
| 409 | `SESSION_BUSY` | `services/domain.py` | 会话正处于人工接管中，暂不可发起 AI 生成 |
| 409 | `SESSION_STATE_CHANGED` | `routes/sessions.py` | 会话状态已变更 |
| 409 | `VERSION_CHANGED` | `routes/admin.py` | 教材发布/回滚并发版本冲突 |
| 410 | `EVENT_CURSOR_EXPIRED` | `routes/events.py` | SSE 游标早于已清理的事件窗口，前端需全量刷新 |
| 413 | `FILE_TOO_LARGE` | `routes/admin.py` | 上传文件超过 `KB_MAX_UPLOAD_MB` |
| 415 | `UNSUPPORTED_FORMAT` | `routes/admin.py` | 不支持的文件后缀 |
| 422 | `INVALID_CURSOR` | `routes/events.py`, `routes/sessions.py` | 分页/事件游标非法 |
| 422 | `INVALID_DOCUMENT` | `routes/admin.py` | 空文件、缺必填元数据或 PDF 魔数不符 |
| 422 | `INVALID_IDEMPOTENCY_KEY` | `services/domain.py` | 幂等键为空或超长（>255） |
| 422 | `INVALID_MESSAGE` | `routes/handoffs.py` | 教师回复内容不合法 |
| 422 | `INVALID_NEW_PASSWORD` | `routes/identity.py`, `routes/users.py` | 新密码不符合复杂度/长度（≥10）要求 |
| 422 | `INVALID_RESPONSE_MODE` | `routes/sessions.py` | `response_mode` 非 `normal`/`stream` |
| 422 | `INVALID_SUBJECTS` | `services/domain.py` | `subject_ids` 格式非法 |
| 422 | `SUBJECT_DISABLED` | `services/domain.py` | 包含未启用学科 |
| 422 | `UNKNOWN_SUBJECT` | `routes/admin.py` | 未知或禁用学科 |
| 422 | `VALIDATION_ERROR` | `main.py` | Pydantic 请求参数校验失败 |
| 429 | `LOGIN_LIMIT` | `routes/identity.py` | 5 分钟内登录失败达 8 次限流 |
| 429 | `RATE_LIMITED` | `services/domain.py` | 并发任务数（≥3）或每分钟提问数（≥20）超限 |
| 503 | `DATABASE_UNAVAILABLE` | `main.py` | 数据库操作异常 |
| 503 | `DEPENDENCY_UNAVAILABLE` | `routes/health.py`, `routes/identity.py` | MySQL/Redis 依赖不可用 |
| 503 | `MILVUS_UNAVAILABLE` | `routes/health.py` | Milvus 向量服务不可用 |

---

## 三、SSE 对外事件基线（12 类）

订阅端点：`GET /api/v1/events?after={seq}`（支持 `Last-Event-ID` 请求头），心跳帧 `: heartbeat\n\n`。

| 事件名 (`event`) | 产生模块 | 示例 `data` 载荷 |
| --- | --- | --- |
| `generation.queued` | `services/domain.py` | `{"generation_id":"...","session_id":"...","revision":1,"user_message_id":"...","assistant_message_id":"...","status":"queued","events_after":"12","mode":"openai_compatible"}` |
| `generation.started` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"...","stage":"understand"}` |
| `agent.status` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"...","stage":"understand"}` |
| `message.delta` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"...","seq":1,"answer_kind":"textbook","delta":"**结论** ..."}` |
| `message.completed` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"...","status":"completed","finish_reason":"stop"}` |
| `generation.retry_wait` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"..."}` |
| `generation.cancelled` | `services/domain.py` | `{"session_id":"...","generation_id":"...","revision":1}` |
| `generation.failed` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"...","reason_code":"provider_unavailable"}` |
| `generation.handed_off` | `workers/runner.py` | `{"session_id":"...","revision":1,"generation_id":"...","message_id":"...","reason_code":"conflicting_evidence","handoff_id":"...","handoff_status":"pending"}` |
| `handoff.updated` | `services/domain.py`, `routes/handoffs.py`, `workers/runner.py` | `{"session_id":"...","revision":1,"handoff_id":"...","handoff_status":"pending","message_id":"...","notice":"..."}` |
| `teacher.message.created` | `routes/handoffs.py` | `{"session_id":"...","revision":1,"handoff_id":"...","message_id":"..."}` |
| `session.cleared` | `routes/sessions.py` | `{"session_id":"...","revision":2}` |

> **Java 化契约红线**：对外 SSE 必须严格保持上述 12 类事件名与核心字段兼容，严禁将 LangGraph 内部节点名泄漏到前端事件中。
