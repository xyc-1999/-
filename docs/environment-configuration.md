# 环境变量与硅基流动接入说明

模板为项目根目录的 [.env.example](../.env.example)，适用于 [智能问答技术设计 v0.4](intelligent-qa-technical-design.md)。它覆盖 API、RAG Agent、MySQL、Redis Streams、Worker、Milvus、教材入库、SSE 与演示身份。

## 1. 如何使用模板

演示模式无需硅基流动 Key。根据部署方式配置数据库和 Redis 连接，保留已有的本地配置。新环境没有 `.env` 时可以执行：

```powershell
if (-not (Test-Path -LiteralPath '.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination '.env'
}
```

模板没有真实密钥，`replace-with-...` 都需要替换。`.env` 已被 Git 忽略；团队可以提交 `.env.example` 作为配置约定。

本项目的配置项按技术设计第 13 章定义。

## 2. 硅基流动的配置

硅基流动支持 OpenAI 兼容调用，Base URL 为 `https://api.siliconflow.cn/v1`，可通过项目依赖 `langchain-openai` 接入。[官方快速上手](https://api-docs.siliconflow.cn/docs/userguide/quickstart)

| 配置 | 模板取值与用途 |
| --- | --- |
| `SILICONFLOW_API_KEY` | 留空，使用时填入控制台创建的 Key |
| `MODEL_API_KEY` | 引用 `${SILICONFLOW_API_KEY}`，供聊天适配器读取 |
| `MODEL_BASE_URL` | 硅基流动 OpenAI 兼容地址 |
| `LLM_CHAT_MODEL` | `Qwen/Qwen2.5-7B-Instruct`，作为工具调用与 JSON 输出的起始联调模型 |
| `LLM_VERIFIER_MODEL` | 默认与聊天模型相同；同模型复核不能保证无幻觉 |
| `MODEL_API_STYLE` | `chat_completions`，明确使用聊天接口 |
| `EMBEDDING_MODEL` | `Qwen/Qwen3-Embedding-0.6B`，与聊天模型分开配置 |
| `EMBEDDING_DIMENSION` | `1024`，须与 API 实际输出和 Milvus 集合一致 |

聊天示例选用本机联测通过的模型，方便开始联调，不宣称该模型最便宜或适合所有学科。模型名称、权限、价格与能力以账号控制台为准；真实接入前须验证工具调用、结构化输出、时延与费用。不支持必要能力时应报告配置不兼容。[Function Calling](https://docs.siliconflow.cn/docs/userguide/guides/function-calling)、[JSON 输出说明](https://docs.siliconflow.cn/docs/userguide/guides/json-mode)

嵌入 API 列出 `Qwen/Qwen3-Embedding-0.6B` 支持 `1024` 等输出维度。适配器要将 `EMBEDDING_DIMENSION` 作为 API 的 `dimensions` 参数，并检查实际返回数组长度；不能对不支持该参数的模型一概传入。换模型或维度时，新建集合并重建索引，同时更新 `EMBEDDING_SPACE_VERSION` 和 `MILVUS_COLLECTION`。[官方嵌入 API](https://api-docs.siliconflow.cn/docs/api/embeddings-post)

## 3. 三种运行组合

模板默认保持已确认的模拟原型范围。本机已启用硅基流动。设置 MODEL_PROVIDER=openai_compatible，配置 MODEL_API_KEY 或 SILICONFLOW_API_KEY，设置 RETRIEVAL_PROVIDER=milvus、EMBEDDING_PROVIDER=openai_compatible。修改后在项目根目录执行 docker compose up -d --build。切换前应等队列清空。模型会收到当前问题、最近一条学生提问和用于作答的示例片段。

| 组合 | `MODEL_PROVIDER` | `RETRIEVAL_PROVIDER` | `EMBEDDING_PROVIDER` | 用途 |
| --- | --- | --- | --- | --- |
| 原型演示 | `mock` | `mock` | `mock` | 验证 AI、教师转接与状态流程，无需模型 Key 或 Milvus |
| 聊天协议联调 | `openai_compatible` | `mock` | `mock` | 验证硅基流动调用、工具参数与校验；演示资料不代表真实 RAG 效果 |
| 真实 RAG 联调 | `openai_compatible` | `milvus` | `openai_compatible` | 硅基流动聊天、独立嵌入、Milvus 与已授权教材 |

本机使用真实 RAG 联调组合，详见[知识库指南](knowledge-base.md)。Docker 部署需要先启动 Milvus 网络。首次启动 KB Worker 自动建库和集合。

真实模式缺 Key、URL 无效、模型不支持必要参数、向量维度不符等情况，必须明确报告；不应静默切回 mock。`MODEL_STARTUP_PROBE_ENABLED=false` 表示启动时不自动发起模型探测请求；模型连通性与能力测试应显式运行。

### 教材入库与 MinerU

| 项目配置 | 示例值 | 使用时机 |
| --- | --- | --- |
| `KB_PDF_PARSER` | `mineru` | 真实教材入库 Worker 的 PDF 解析器选择 |
| `KB_MINERU_EXECUTABLE` | `mineru-kit` | 解析进程可从 PATH 找到命令时使用；也可填写项目环境中可执行文件的绝对路径 |

这两项是本项目预留给入库适配器的配置，当前 API 和问答 Worker 不读取。Windows 宿主机可用 `conda run -n edu_rag where.exe mineru-kit` 查询实际路径。以后若入库 Worker 运行在 Linux 容器，应在该容器内提供解析器或可访问的 Linux 可执行路径。现有容器不能直接使用 Windows Conda 的 exe。

本地 PDF 解析无需硅基流动密钥或 Milvus 凭证。解析完成后才使用 `KB_CHUNK_SIZE`、`KB_CHUNK_OVERLAP` 和 `KB_CHUNKING_VERSION` 控制分片；嵌入和向量库配置属于后续步骤。运行当前模拟服务不需要更新现有私有 `.env`。真实入库适配器完成后，再从模板补上这两项。

## 4. 配置加载契约

新原型由 Pydantic Settings 加载配置：

- 明确从项目根目录的 `.env` 加载；进程环境变量优先于文件。
- `${变量名}` 引用遵循 `python-dotenv` 语法，引用项先声明；Vue/Vite 或其他加载器的行为可能不同。
- 列表配置按 JSON 解析，例如 `CORS_ALLOWED_ORIGINS`；数字、布尔值与枚举需在启动时验证。
- `DATABASE_URL` / `REDIS_URL` 为应用最终连接配置；分项变量便于填写模板与基础设施初始化。若修改分项，须重新加载配置；启动时检测分项和 URL 的冲突。
- URL 中的用户名和密码必须按 URL 规则编码。若真实密码含 `@`、`#`、`/` 等字符，应将编码后的凭证写入 URL；分项密码仍保存原始值供基础设施初始化。
- 后端在宿主机运行时使用 `127.0.0.1`；在容器中运行时，数据库地址改成对应 Compose 服务名。容器内的 `127.0.0.1` 指向容器自身。

关键约束包括：`TASK_HEARTBEAT_SECONDS < TASK_LEASE_SECONDS`；`GENERATION_TIMEOUT_SECONDS <= TASK_TOTAL_BUDGET_SECONDS`；所有步骤、重试和排队共享任务总预算；`KB_CHUNK_OVERLAP < KB_CHUNK_SIZE`；候选数量和并发必须为正数。生产模式拒绝演示身份、占位密码和 `SESSION_COOKIE_SECURE=false`。

Milvus 读取凭证和写入凭证分别为 `MILVUS_TOKEN`、`MILVUS_WRITE_TOKEN`；后续按角色分配权限，不能把管理凭证交给学生请求路径。

## 5. 业务规则与前端边界

`ANSWER_RELEASE_POLICY=verified_only`、`AUTO_HANDOFF_ENABLED=true`、`ALLOW_MOCK_FALLBACK=false` 表示本项目的固定边界。新原型应拒绝关闭证据检查或自动转教师。无知识匹配、依据不足或校验失败时，程序创建教师任务；事务提交成功后，才向学生显示真实转接状态。仅在环境变量中写下这些值不会自动实现业务规则。

`MODEL_SDK_MAX_RETRIES=0` 关闭 SDK 隐式重试，由任务层结合截止时间和 `JOB_MAX_ATTEMPTS` 控制有限技术重试；无依据属于业务结果，不是可重试的模型故障。未经审核的草稿与模型内部推理不进入学生 SSE。

Vue 前端只需要公开 API 路径（通常为同源 `/api`）。硅基流动 Key、数据库密码、Redis 和 Milvus 凭证全部留在服务端，不创建包含这些值的 `VITE_*` 变量。MySQL、Redis 和 Milvus 的服务部署参见[依赖安装说明](dependency-installation.md)。

## 6. 前端开发配置

在 `prototype/web` 目录启动 Vite。默认配置适用于根目录 Compose，无需额外创建前端环境文件。

| 变量 | 设置位置 | 作用 |
| --- | --- | --- |
| `API_TARGET` | 启动 Vite 的 PowerShell 进程 | 代理目标默认是 `http://127.0.0.1:8901`。直接运行 Uvicorn 时可先执行 `$env:API_TARGET = "http://127.0.0.1:8900"`。目标地址不附加 `/api/v1`。 |
| `VITE_TEACHER_HOURS` | 启动前的环境变量或 `prototype/web/.env.local` | 公开显示的教师服务时段，未配置时显示“暂未公布”。该值只控制文案，排班和在线状态由业务系统决定。 |

修改后重启 Vite。静态构建会固化公开变量，变更展示内容后需要重新构建。
