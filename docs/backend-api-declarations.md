# 知问学堂后端接口索引

接口统一使用 `/api/v1` 前缀。启动服务后打开[交互文档](http://127.0.0.1:8901/docs)查看请求参数。路由由 [main.py](../prototype/api/app/main.py) 注册，下面列出常用入口。

| 操作 | 方法与路径 | 实现 |
| --- | --- | --- |
| 登录、当前用户、退出 | POST /auth/sign-in、GET /me、POST /auth/sign-out | [identity.py](../prototype/api/app/routes/identity.py) |
| 注册、资料与账号管理 | POST /auth/register/{role}、GET /me/profile、GET /admin/users | [users.py](../prototype/api/app/routes/users.py) |
| 创建会话、提问、查看历史 | POST /sessions、POST /sessions/{id}/generations、GET /sessions/{id}/messages | [sessions.py](../prototype/api/app/routes/sessions.py) |
| 查询、停止、重试 | GET /generations/{id}、POST /generations/{id}/cancel、POST /generations/{id}/retry | [generations.py](../prototype/api/app/routes/generations.py) |
| 接收消息事件 | GET /events | [events.py](../prototype/api/app/routes/events.py) |
| 查看、领取、回复、解决 | GET /handoffs、POST /handoffs/{id}/claim、POST /handoffs/{id}/replies、POST /handoffs/{id}/resolve | [handoffs.py](../prototype/api/app/routes/handoffs.py) |
| 上传和发布教材 | POST /admin/knowledge/documents、POST /admin/knowledge/documents/{id}/publish | [admin.py](../prototype/api/app/routes/admin.py) |
| 查询执行记录 | GET /admin/agent-logs、GET /admin/agent-logs/{generation_id} | [agent_logs.py](../prototype/api/app/routes/agent_logs.py) |

管理员可用 GET /admin/agent-logs/outcomes/summary 查看按 status、reason_code 分组的 total。生成失败时返回 failed 和 notice，SSE 发送 generation.failed。失败或取消的历史消息包含 generation_id，可用于重试。

登录后保留会话 Cookie，从 `GET /me` 获取 CSRF 令牌。受保护的写操作携带 `X-CSRF-Token`，要求幂等的请求还须携带 `Idempotency-Key`。调用示例见[前端客户端](../prototype/web/src/api/client.js)。
