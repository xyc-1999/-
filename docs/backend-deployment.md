# 本机后端部署与联调

本项目位于 `D:\PythonProject\edu_rag`。Windows 通过 WSL 的 Ubuntu-24.04 运行 Docker Engine 和 Compose。浏览器打开 [接口文档](http://127.0.0.1:8901/docs)，[就绪检查](http://127.0.0.1:8901/api/v1/health/ready) 应返回 `{"status":"ready"}`。

## 从学生问题到教师回复

| 组件 | 负责的工作 |
| --- | --- |
| api | 校验身份、会话和学科，将提问、助手占位消息及待派送记录一起提交到 MySQL |
| mysql | 保存会话、消息、教材目录、生成状态、教师归属、幂等记录、审计和可补取事件 |
| dispatcher | 从 MySQL 领取待派送记录，提交领取事务后向 Redis 写入任务 |
| redis | 通过 Streams 消费组把任务交给 Worker，支持未确认投递的接管 |
| worker | 运行 LangGraph；检索、核对证据并审核答案，成功后提交答案和分段事件；无法作答时在事务中建立教师任务 |
| reconciler | 独立扫描超时、租约失效、延迟重试、未领取的派送和到期教师领取记录 |

学生等待教师时，后续发言进入同一会话；教师领取后可以回复。教师结束答疑，学生下一次提问重新进入 Agent。会话清空会增加版本号，迟到的 AI 和教师写入须通过版本校验。

## 启停与重新打包

在 Windows PowerShell 中执行。首次启动若 WSL 自动退出，可保持一个 Ubuntu 终端打开。数据库和 Redis 使用项目命名卷，API 仅映射 Windows 回环地址。首次运行时 API 执行幂等建表和演示数据初始化。当前数据库服务凭据沿用本机演示模板；正式部署需独立配置账号、口令和身份系统。

```powershell
cd D:\PythonProject\edu_rag
wsl -d Ubuntu-24.04 -u root -- service docker start
wsl -d Ubuntu-24.04 -u root -- docker compose build api
wsl -d Ubuntu-24.04 -u root -- docker compose up -d --no-build
wsl -d Ubuntu-24.04 -u root -- docker compose ps
Invoke-RestMethod http://127.0.0.1:8901/api/v1/health/ready
```

查看后台状态可执行 `wsl -d Ubuntu-24.04 -u root -- docker compose logs --tail=50 api worker dispatcher reconciler`。完成调试后执行 `wsl -d Ubuntu-24.04 -u root -- docker compose stop`，下次使用相同的启动命令。修改 Python 源码后重新构建 api 镜像并执行 up，四个后端进程共享该镜像。

## 浏览器联调

根目录 Compose 启动 API、Worker、Dispatcher、Reconciler、MySQL 和 Redis。前端另开 PowerShell 按[前端说明](../prototype/web/README.md)运行。浏览器访问 5173，开发代理连接 Windows 的 8901，Compose 再将请求映射到 API 容器的 8900。停止前端用 Ctrl+C，停止后端用上面的 Compose 命令。

## 调用与复测

1. 使用 POST /api/v1/auth/sign-in 进行账号密码验证，见[账号登录说明](account-login.md)。
2. 使用 `POST /api/v1/sessions` 创建会话，保存响应中的 `id` 和 `revision`。对该会话的 `/generations` 发送技术文档第 10.3 节的请求，并附上唯一的 `Idempotency-Key`。
3. 提问“如何理解一元二次方程的判别式？”并选择数学可验证示例引用。输入完整但超出示例资料的问题，结果应为 `handed_off`。用独立客户端以 `teacher` 登录即可领取、回复、标记解决。
4. `response_mode=stream` 返回 202；用 `events_after` 订阅 `GET /api/v1/events?after=...`。普通模式使用 `normal`，超过等待窗口后仍可按任务 ID 查询。取消后重试会关联原用户消息。
5. 登录后进入对应工作台，首次使用需修改密码。

```powershell
cd D:\PythonProject\edu_rag
conda activate edu_rag
Push-Location prototype\api
python -B -m unittest discover -s tests -v
Pop-Location
python -B prototype/api/tests/smoke_backend.py
python -B prototype/api/tests/smoke_recovery.py
```

最后一个脚本会短暂停止本项目的 Worker 和 Redis，验证恢复后再启动它们。仅在本地演示环境空闲时运行。

## 开发与排查记录

| 现象或风险 | 处理与验证方法 |
| --- | --- |
| Windows 上 8900 返回旧的 501 声明响应 | 新后端使用宿主 8901，容器内部仍为 8900。从 Windows 访问就绪接口并实际提交问题确认连接到了新版 |
| 镜像与本机源码的目录深度不同 | 配置加载沿父目录查找 .env，容器由 Compose 注入环境变量；构建上下文排除密钥文件 |
| Redis 写入和 MySQL 更新可能只完成一侧 | 用 Outbox、限时派送权、任务版本和执行令牌判断合法投递；Redis 停止时，MySQL 补偿进程仍可办理超时转教师 |
| 页面重新提交可能生成两次回答 | 事务中绑定用户、操作、幂等键和请求摘要；重复请求复用结果，键相同但正文不同返回冲突 |
| 教师已接管或会话已清空后，旧答案可能晚到 | 发布前再次校验活动任务、会话版本、租约及执行令牌；教材发布状态和学科启用状态也在提交前复核 |
| 需要按不同权限复现 | 联调脚本建立独立客户端，会话结束时注销并逻辑删除测试会话；审计和历史记录按原型规则保留 |

真实模型质量、教材向量检索质量、生产性能以及全部进程崩溃时序需在对应环境单独验收。

## 本机验证结果（2026-12-11）

- Windows 通过 8901 访问就绪检查成功，运行时 OpenAPI 列出 36 项 HTTP 操作。
- 8 个 Agent 单元测试全部通过。真实 MySQL 与 Redis 联调覆盖数学示例答题、无依据转教师、幂等重放、教师回复、越权拒绝、反馈和清空隔离。
- 暂停 Worker 后取消并重试，验证新任务引用原用户消息；SSE 补取的回答可由分段事件重建。
- 暂停 Redis 后提交问题，MySQL 成功登记，补偿进程在排队超时后转教师。两名教师并发领取只有一人成功；演练结束后恢复 Redis 和 Worker，并重新通过就绪检查。
- 管理接口验证了学科创建与停用、模拟资料登记与发布/下架、授权下载脱敏 CSV。联调使用独立测试会话，管理验证留下一个停用的测试学科和一份下架的示例资料。
