# 部署、依赖与环境配置指南

本文合并原 `dependency-installation.md`、`environment-configuration.md` 与 `backend-deployment.md`，统一说明项目依赖、环境变量与模型模式、本地部署启动及日常维护。

> 以下终端命令默认在 Windows PowerShell 的项目根目录执行。准备 Conda、Node.js 和安装了 Docker Engine、Compose 的 WSL `Ubuntu-24.04`（账号初始化脚本直接调用该发行版）。

---

## 1. 依赖安装与清单

### 1.1 Python 依赖

后端运行、MinerU 教材解析、开发和测试工具统一声明在 [requirements.txt](../requirements.txt)。Conda 环境文件和后端 Dockerfile 都引用这份清单。

已有 `edu_rag` 环境时，执行以下命令安装并验证：

```powershell
conda activate edu_rag
python -m pip install -r requirements.txt
python -m pip check
mineru-kit parse --help
```

首次创建 Conda 环境执行 `conda env create -f environment.yml`。使用 venv 时，可用 `py -3.12 -m venv .venv` 创建环境，再用该环境的 Python 安装同一份清单。直接依赖已固定版本，传递依赖由 pip 解析。MinerU CLI 验证通过后，教材解析质量仍需用授权样章检验。

#### 依赖与技术设计的对应关系

| 模块 | Python 包 | 说明 |
| --- | --- | --- |
| API 与 SSE | `fastapi`、`uvicorn[standard]` | SSE 可使用 FastAPI/Starlette 的流式响应，不必再增加任务框架 |
| 参数与配置 | `pydantic`、`pydantic-settings` | 请求、工具参数、环境配置校验；配置库支持 `.env` |
| 文件上传 | `python-multipart` | 接收教材文件 |
| Agent 编排 | `langgraph`、`langchain-core` | 组织理解、检索、证据检查、生成、校验和转教师节点 |
| 真实模型与嵌入 | `langchain-openai` | 为支持相应协议的服务提供适配基础；实际模型须验证工具调用和结构化输出能力 |
| 教材分片 | `langchain-text-splitters` | 提供分片工具；章节、公式完整性仍由业务规则处理 |
| MySQL | `SQLAlchemy[asyncio]`、`aiomysql`、`alembic`、`cryptography` | 异步访问、迁移及 MySQL SHA-2 认证所需加密支持 |
| Redis Streams | `redis` | 使用 `redis.asyncio`，实现读取、ACK、超时接管和有界重试；客户端版本号不代表服务端版本号 |
| 向量检索 | `pymilvus` | 连接远程 Milvus，SDK 与服务端组合必须另行联调 |
| PDF 解析 | `mineru` | 输出教材内容与来源定位，交给项目的章节分片程序处理 |
| HTTP、日志与重试 | `httpx`、`python-json-logger`、`tenacity` | 有超时的外部调用、脱敏结构日志、有限技术重试 |

原型默认保持 `MODEL_PROVIDER=mock`、`RETRIEVAL_PROVIDER=mock`。安装真实接入库不会自动启用真实检索、下载本地模型或调用付费接口；真实模式失败也不能静默切回模拟结果。聊天和嵌入模型可分别配置，不假设它们是同一个模型。

转教师是业务状态机与 MySQL 事务的一部分，不需要一个“转教师专用包”。同样，Redis 客户端或 LangGraph 不会自动提供 Outbox、幂等、租约、答案审核与禁止无依据回答等业务规则，仍需按技术文档实现。

MySQL、Redis 和 Milvus 是独立服务，安装 Python 客户端后还需按第 3 节启动两组 Compose 服务。

### 1.2 前端依赖

已有 Vue 3 + JavaScript 工程。依赖见 [package.json](../prototype/web/package.json)，确切版本见 [package-lock.json](../prototype/web/package-lock.json)。锁文件中 Vite 的 Node.js 要求为 `^20.19.0 || >=22.12.0`，本机此前使用 Node.js 24。

```powershell
Set-Location prototype/web
node --version
npm.cmd ci
npm.cmd run build
```

`ci` 按锁文件重新安装前端依赖，构建产物位于 `dist/`。Vue Router、Pinia、Element Plus、Lucide、markdown-it、KaTeX 和 DOMPurify 均通过 npm 安装。详见[前端指南](../prototype/web/README.md)。

---

## 2. 环境配置与硅基流动接入

从[环境模板](../.env.example)复制出根目录 `.env`：

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

分别填写 `MYSQL_PASSWORD`、`MYSQL_ROOT_PASSWORD`、`REDIS_PASSWORD`，并为 `SESSION_SECRET_KEY` 设置独立随机值。已有数据卷需要使用建库时的密码。模板中的变量包含预留项，实际行为以应用读取的配置为准。密钥只保存在后端环境中，勿放入前端源码、截图或提交记录。

### 2.1 选择答疑模式

| 用途 | MODEL_PROVIDER | RETRIEVAL_PROVIDER | EMBEDDING_PROVIDER |
| --- | --- | --- | --- |
| 内置样例 | `mock` | `mock` | `mock` |
| 真实聊天模型配合模拟检索 | `openai_compatible` | `mock` | `mock` |
| 导入自己的教材并检索 | `openai_compatible` | `milvus` | `openai_compatible` |

使用真实模型时在本地设置 `SILICONFLOW_API_KEY`。模板中的 `MODEL_API_KEY` 和 `EMBEDDING_API_KEY` 默认引用它。聊天和向量接口地址均为 `https://api.siliconflow.cn/v1`，聊天协议为 `chat_completions`。通过 `LLM_CHAT_MODEL` 与 `LLM_VERIFIER_MODEL` 指定生成和复核模型。模板默认使用 `Qwen/Qwen2.5-7B-Instruct` 仅作起始占位；实测联调推荐跨模型分离配置：

```ini
LLM_CHAT_MODEL=Qwen/Qwen2.5-32B-Instruct
LLM_VERIFIER_MODEL=deepseek-ai/DeepSeek-V3
```

跨模型分离配置可显著降低格式重试率与自审偏见。真实模式会将问题和相关内容交给模型服务，教材入库还会把分片发送到嵌入接口，只上传有权使用的资料。

### 2.2 检索、复核与服务地址

- `EMBEDDING_MODEL` 和 `EMBEDDING_DIMENSION` 须匹配。变更向量空间、分片规则或维度时，按[教材知识库说明](knowledge-base.md)新建集合并重新入库。
- `AGENT_GENERAL_ANSWER_ENABLED` 控制资料不足时能否尝试通用解答。`AGENT_MAX_CORRECTION_ATTEMPTS` 控制教材和通用答案修正次数，最多一次。
- `MODEL_MAX_RETRIES` 控制单次 Worker 执行内模型调用共享的额外尝试次数。`AGENT_TRACE_ENABLED` 控制节点记录，详见[路由与执行排查](agent-routing-and-troubleshooting.md)。
- [Compose](../compose.yaml) 在容器内设置 MySQL 和 Redis 主机，并清空两个连接 URL，让[存储模块](../prototype/api/app/storage.py)按分项配置组装连接。Milvus 地址覆盖为 `http://milvus-standalone:19530`。
- 浏览器访问 `5173`，Vite 代理将 `/api` 转发给本机 `8901`（映射到容器 `8900`）。开发时可用 `API_TARGET` 指定代理目标。修改后端配置后重新执行 Compose 的 `up -d --no-build`，并检查就绪接口。

### 2.3 连续问答窗口与生成超时

- `MEMORY_WINDOW_MESSAGES`：默认取最近 `20` 条已完成的师生及 AI 消息（范围 `0~40`）。设置为 `0` 可关闭历史传入。
- `MEMORY_MAX_CHARS`（代码默认 `8000`）：总字符预算。超出总预算时整条淘汰更早的消息，避免留下残缺片段。
- `MEMORY_PER_MESSAGE_CHARS`（代码默认 `2000`）：单条上限。超出时保留首尾（约 `60%` 开头与 `40%` 结尾，确保最终结论和验算不丢失）。
- `MODEL_DRAFT_TIMEOUT_SECONDS`（默认 `38` 秒）：生成正文的读取超时取该值与 `MODEL_REQUEST_TIMEOUT_SECONDS` 中较大者。
- `LLM_DRAFT_MAX_TOKENS`（代码默认 `2400`，不超过 `LLM_MAX_TOKENS`）：单次草稿输出上限；分类、评估与复核请求上限为 `min(LLM_MAX_TOKENS, 640)`。生成、重试和复核仍受任务截止时间约束。

> 上述 `MEMORY_MAX_CHARS`、`MEMORY_PER_MESSAGE_CHARS`、`LLM_DRAFT_MAX_TOKENS` 均已在代码中读取并提供默认值，如需覆盖可直接写入本地 `.env`。

---

## 3. 本地部署与启动步骤

### 3.1 启动 Milvus 与后端服务

```powershell
wsl -d Ubuntu-24.04 -u root -- service docker start
wsl -d Ubuntu-24.04 -u root -- docker compose -p edu-rag-milvus -f deploy/milvus/compose.yaml up -d
wsl -d Ubuntu-24.04 -u root -- docker compose -p edu-rag-milvus -f deploy/milvus/compose.yaml ps
```

等待 Milvus 就绪。它提供根项目需要的外部网络 `milvus`。即使问答使用模拟检索，完整部署中的 `kb-worker` 启动时也会连接 Milvus。

> **Windows WSL2 防休眠提示**：若没有前台 WSL 会话，WSL2 在闲置十几秒后可能自动挂起并停止 Docker，导致前端代理 `127.0.0.1:8901` 报 `ECONNREFUSED` / `500`。测试期间建议另开一个 PowerShell 窗口运行 `wsl -d Ubuntu-24.04 -u root -- sleep infinity` 保持 WSL2 在线，测试结束后关闭即可。

```powershell
wsl -d Ubuntu-24.04 -u root -- docker compose build api
wsl -d Ubuntu-24.04 -u root -- docker compose up -d --no-build
wsl -d Ubuntu-24.04 -u root -- docker compose ps
Invoke-RestMethod http://127.0.0.1:8901/api/v1/health/ready
```

`api`、`worker`、`kb-worker`、`dispatcher` 和 `reconciler` 共用一个镜像。首次启动会建表，真实检索还需等待教材进程初始化集合。就绪接口检查 MySQL、Redis 和启用的 Milvus 索引；返回 `ready` 后仍需实际提问验证模型。

### 3.2 初始化账号并启动前端

首次部署在项目根目录运行 `python prototype/api/bootstrap_accounts.py`，按[账号说明](accounts-and-auth.md)获取预置账号的初始密码。日常启动跳过该步骤。

```powershell
Set-Location prototype/web
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开[登录页](http://127.0.0.1:5173/#/login)。依赖已安装且锁文件未变时可跳过 `npm.cmd ci`。更新[系统提示词](agent-prompts.md)或调整分流后，需要重建后端镜像并更新 `worker`。管理端统计接口由 `api` 提供，超时处理由 `reconciler` 负责。

---

## 4. 日常维护

修改 Python 代码后重新构建镜像，修改环境变量后重新执行 `up -d --no-build`。查看服务状态与日志：

```powershell
wsl -d Ubuntu-24.04 -u root -- docker compose ps
wsl -d Ubuntu-24.04 -u root -- docker compose logs --tail=50 api worker kb-worker dispatcher reconciler
```

前端按 `Ctrl+C` 停止。依次停止应用和 Milvus，保留数据卷：

```powershell
wsl -d Ubuntu-24.04 -u root -- docker compose stop
wsl -d Ubuntu-24.04 -u root -- docker compose -p edu-rag-milvus -f deploy/milvus/compose.yaml stop
```
