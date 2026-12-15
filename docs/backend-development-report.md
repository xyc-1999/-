# 后端开发与测试记录

日期：2026-12-14

## 交付范围

依据产品需求文档与技术设计 v0.4 的原型交付范围，后端覆盖 FastAPI API、演示身份与角色权限、会话和消息、LangGraph RAG Agent、教师接管、MySQL 持久化、Redis Streams 派送/重试/恢复、SSE 事件、管理端学科与演示知识目录、健康检查及 Docker Compose 服务。代码位置为 prototype/api/app/，数据库初始化定义为 prototype/api/app/schema.sql。

当前模型和教材检索明确使用 Mock Provider；真实硅基流动、Milvus 检索、MinerU 入库 Worker 与真实教材审核尚属技术文档定义的后续接入。原型可以验证流程，不代表真实 RAG 答案质量或生产能力。

## 对照文档发现并处理的问题

| 问题 | 处理过程与结果 |
| --- | --- |
| 技术设计第 1.3 节仍写“当前阶段仅声明 API”，与后续完整后端开发要求冲突 | 以用户后续明确的完整后端开发要求为当前范围；更新第 1.3 节，并标明真实 Provider 与教材入库仍未实现。 |
| API 请求模型把 response_mode 声明成任意字符串，路由额外放行了文档没有定义的 sync | 将模型收紧为 normal 或 stream，移除 sync；补充契约回归测试。 |
| 教师回复的最大长度、非空条件和 expected_revision 下限只在业务流程中部分检查 | 把 8,000 字符、非空和 revision >= 1 加到 Pydantic 请求模型，并加入回归测试。 |
| 第一次测试命中了系统 Python 3.13，未找到 LangGraph | 改用项目指定的 D:/conda/envs/edu_rag/python.exe 执行；单元测试通过。 |
| WSL 命令退出后发行版会停止，Compose 依赖随之重启，导致第一次 HTTP 测试连接被拒 | 在测试期间保持 Ubuntu-24.04 运行，再等待 MySQL/Redis 健康检查完成；健康后两组端到端脚本均通过。 |
| Docker Hub 拉取 python:3.12-slim 元数据超时，无法按最新 Dockerfile 重建镜像 | 保留错误详情并使用本机缓存镜像恢复服务完成既有集成链路测试。镜像重建未成功，因此当前源码尚未打进新镜像；部署前仍需网络恢复后重新构建并复测。 |

## 实现要点

- Agent 顺序执行理解、澄清、检索、证据判断、草稿、答案审核与发布；证据不足或校验失败不发布课程答案，转教师任务。
- Worker 通过 MySQL Outbox、Redis Streams 消费组、执行租约和 Reconciler 完成派送、超时与重试恢复。
- 教师回复与事件在同一事务写入，学生通过同一会话和 SSE 收到回复；会话 revision 阻止清空前的迟到结果回写。
- 登录使用演示身份和服务端 Cookie/CSRF；教师学科授权、对象归属和管理员角色在 API 层检查。
- prototype/api/app/openapi.json 已从 FastAPI 当前路由生成，供前后端对照真实请求模型。

## 测试记录

| 检查 | 结果 |
| --- | --- |
| 当前源码 AST 解析 | 24 个 Python 文件通过。 |
| Agent 与 API 契约单元测试 | 10 项通过，覆盖安全回答/自动转教师/草稿拒绝、超时取消、response_mode 和教师回复字段限制。 |
| smoke_backend.py | 通过：验证回答、幂等重放、教师领取/释放/回复/解决、越权、反馈及清空隔离。 |
| smoke_recovery.py | 通过：验证取消与重试、SSE 补取、Redis 故障补偿和并发领取。 |
| 最新 Docker 镜像构建 | 未通过：Docker Hub python:3.12-slim 元数据请求超时；随后将本次 app 源码同步到本机 API 容器并重启，在缓存镜像提供的 MySQL/Redis 环境中重跑两项集成测试并通过；这验证了当前 API 源码和未变更 Worker 源码的联动，但仍不等同于 Dockerfile 新镜像构建验证。 |

复测命令：

    cd D:/PythonProject/edu_rag/prototype/api
    D:/conda/envs/edu_rag/python.exe -B -m unittest discover -s tests -v
    cd D:/PythonProject/edu_rag
    D:/conda/envs/edu_rag/python.exe -B prototype/api/tests/smoke_backend.py
    D:/conda/envs/edu_rag/python.exe -B prototype/api/tests/smoke_recovery.py

## 后续明确事项

1. 网络可访问 Docker Hub 后重建 edu-rag-backend:local 并对新镜像重跑上述集成测试。
2. 依据已确认的 Provider 接口实现真实硅基流动模型、独立嵌入与 Milvus 检索，并验证无凭证/服务异常时不静默退回 Mock。
3. 知识库真实上传、MinerU 解析、版本化分片、审核发布及 Milvus 集合构建尚需实现与验收。
4. 后端交付时未包含 Vue 前端。2026-12-14 复核时，三个工作台均已有源码，详见[前端联调记录](../prototype/web/README.md)。

## 2026-12-14 联测记录

在 edu_rag 环境中，10 项单元测试、后端冒烟、隔离环境故障恢复、2 组浏览器回归和前端构建均通过。故障恢复覆盖取消、重试、断线补取、Redis 停机和教师并发接单。

硅基流动配置的 Pro/zai-org/GLM-5.1 返回 HTTP 403（30003）。联测单独指定 Qwen/Qwen2.5-7B-Instruct，结构化回答和工具调用通过。未改默认配置。Qwen/Qwen3-Embedding-0.6B 返回 1024 维向量。Milvus 原容器属于 edu-rag-milvus，启动已有容器后检索通过。配置中的业务库未创建，测试使用默认库的随机临时集合，已清理。

在项目根目录手动运行以下脚本会向硅基流动发送固定样例，可能计费。

- python prototype/api/tests/smoke_siliconflow.py 使用示例检索。未命中两次后转教师，原因为 no_matching_knowledge。
- python prototype/api/tests/smoke_milvus_live.py 要求本机 Milvus 可用。判别式问题通过校验。三角形面积问题召回无关资料，两次后转教师，原因为 insufficient_evidence。初次断言误将两种原因混同，分开后复测通过。

两项测试使用内存转接记录和示例证据评估规则。网页 Worker 仍使用模拟模型与检索。真实教材上传、MinerU 解析、审核发布及从网页到真实模型和业务向量库的完整流程尚未验证。

## 2026-12-14 网页接入硅基流动

API 和 Worker 已启用 openai_compatible，聊天和复核使用 Qwen/Qwen2.5-7B-Instruct。问候和澄清使用固定文案。教材仅支持示例检索，未接业务 Milvus。新回答在入队时记录模式，历史回答保留模拟标识。

Docker 重建后 10 项单测、两组浏览器回归和前端构建通过。接口复测中一次判别式问题出现 provider_unavailable，已转教师，日志未能确认具体原因。再次验证时判别式回答带引用，三角形面积问题因 no_matching_knowledge 转教师且没有输出答案。两次会话的历史与生成接口均返回 openai_compatible。
