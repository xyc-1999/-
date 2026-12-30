# 后端接口索引与测试联调指南

本文合并原 `backend-api-declarations.md` 与 `backend-development-report.md`，提供 `/api/v1` 常用接口索引、本地单元测试命令及联调脚本说明。

---

## 1. 常用接口索引

接口统一使用 `/api/v1` 前缀。启动服务后打开[交互文档](http://127.0.0.1:8901/docs)查看请求参数。路由由 [main.py](../prototype/api/app/main.py) 注册：

| 操作 | 方法与路径 | 实现 |
| --- | --- | --- |
| 登录、当前用户、退出 | `POST /auth/sign-in`、`GET /me`、`POST /auth/sign-out` | [identity.py](../prototype/api/app/routes/identity.py) |
| 注册、资料与账号管理 | `POST /auth/register/{role}`、`GET /me/profile`、`GET /admin/users` | [users.py](../prototype/api/app/routes/users.py) |
| 创建会话、提问、查看历史 | `POST /sessions`、`POST /sessions/{id}/generations`、`GET /sessions/{id}/messages` | [sessions.py](../prototype/api/app/routes/sessions.py) |
| 查询、停止、重试 | `GET /generations/{id}`、`POST /generations/{id}/cancel`、`POST /generations/{id}/retry` | [generations.py](../prototype/api/app/routes/generations.py) |
| 接收消息事件 | `GET /events` | [events.py](../prototype/api/app/routes/events.py) |
| 查看、领取、回复、解决 | `GET /handoffs`、`POST /handoffs/{id}/claim`、`POST /handoffs/{id}/replies`、`POST /handoffs/{id}/resolve` | [handoffs.py](../prototype/api/app/routes/handoffs.py) |
| 上传和发布教材 | `POST /admin/knowledge/documents`、`POST /admin/knowledge/documents/{id}/publish` | [admin.py](../prototype/api/app/routes/admin.py) |
| 查询执行记录 | `GET /admin/agent-logs`、`GET /admin/agent-logs/{generation_id}` | [agent_logs.py](../prototype/api/app/routes/agent_logs.py) |
| Token 与成本观察仪表盘 | `GET /admin/agent-logs/tokens/dashboard?limit=30&session_id=` | [agent_logs.py](../prototype/api/app/routes/agent_logs.py) |

管理员可用 `GET /admin/agent-logs/outcomes/summary` 查看按 `status`、`reason_code` 分组的 `total`。生成失败时返回 `failed` 和 `notice`，SSE 发送 `generation.failed`。失败或取消的历史消息包含 `generation_id`，可用于重试。

`GET /admin/agent-logs/tokens/dashboard` 仅限管理员调用，`limit` 取值 `1~100`（默认 `30`），可选传入 `session_id` 筛选单会话多轮 Prompt 增长趋势。返回数据优先采用接口返回的 `model_usage`，历史旧记录或缺失时自动回退至 `local_estimate` 估算，并保留 `cached_tokens`、`reasoning_tokens` 及重试/失败损耗统计。支持通过环境变量 `TOKEN_INPUT_CNY_PER_1K` / `TOKEN_OUTPUT_CNY_PER_1K` 覆盖分档单价。

登录后保留会话 Cookie，从 `GET /me` 获取 CSRF 令牌。受保护的写操作携带 `X-CSRF-Token`，要求幂等的请求还须携带 `Idempotency-Key`。调用示例见[前端客户端](../prototype/web/src/api/client.js)。

---

## 2. 本地单元测试

在项目根目录激活[开发环境](deployment-and-config.md)，进入 API 目录执行测试：

```powershell
conda activate edu_rag
Push-Location prototype/api
python -m unittest discover -s tests -v
Pop-Location
```

[测试目录](../prototype/api/tests/)中的 `test_*.py` 覆盖 Agent 路由、通用解答、策略、上下文格式、教材处理和 Token 观察。单元测试不代表线上模型可用。

---

## 3. 服务联调与故障定位

按[部署指南](deployment-and-config.md)启动服务。使用隔离的测试库和测试账号运行 `smoke_*.py`，先阅读各脚本要求。注册和教材测试会写入数据，真实模型测试会调用外部服务。

| 场景 | 对照脚本 | 检查重点 |
| --- | --- | --- |
| 会话与教师答疑 | [smoke_backend.py](../prototype/api/tests/smoke_backend.py) | 生成状态、消息和教师回复 |
| 账号注册 | [smoke_registration.py](../prototype/api/tests/smoke_registration.py) | 邀请码、教师审核和用户管理 |
| 模型调用 | [smoke_siliconflow.py](../prototype/api/tests/smoke_siliconflow.py) | 真实模型、模拟检索、内存转接，覆盖六个固定样例 |
| 教材导入 | [smoke_knowledge.py](../prototype/api/tests/smoke_knowledge.py) | 发布前后检索、下架和恢复 |

若页面提示答题服务暂时不可用，先在管理端查看该任务最后执行的节点，再检查对应进程日志。分类失败时可能还没有检索教材，检索成功时也可能在复核阶段失败。详见[节点排查指南](agent-routing-and-troubleshooting.md)。
