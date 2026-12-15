# 智能问答原型依赖安装说明

依据 [技术设计 v0.4](intelligent-qa-technical-design.md)，为新方案声明 Python 依赖：Vue 3 + JavaScript、FastAPI、LangGraph、MySQL、Redis Streams、Milvus。

环境变量模板见根目录 [.env.example](../.env.example)，硅基流动设置见[环境变量与接入说明](environment-configuration.md)。

## 1. Python 依赖清单

后端运行、MinerU 教材解析、开发和测试工具统一声明在 [requirements.txt](../requirements.txt)。Conda 环境文件和后端 Dockerfile 都引用这份清单。

## 2. 安装与验证

已有 `edu_rag` 环境时，在项目根目录执行以下命令。

```powershell
conda activate edu_rag
python -m pip install -r requirements.txt
python -m pip check
mineru-kit parse --help
```

首次创建 Conda 环境时执行 `conda env create -f environment.yml`。使用 venv 时，可用 `py -3.12 -m venv .venv` 创建环境，再用该环境的 Python 安装同一份清单。直接依赖已固定版本，传递依赖由 pip 解析。MinerU CLI 验证通过后，教材解析质量仍需用授权样章检验。

## 3. 依赖与技术设计的对应关系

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

## 4. Python 清单以外的安装项

MySQL、Redis 和 Milvus 是独立服务；`aiomysql`、`redis`、`pymilvus` 只是连接它们的 Python 客户端。建议按技术文档通过 Docker Compose 部署 MySQL 与 Redis，真实向量集成时再启用 Milvus Standalone 及其官方配套服务。安装 `requirements.txt` 不会启动任何数据库。

Milvus SDK 当前声明为 `pymilvus==3.0.4`，这不要求服务端补丁号也必须是 `3.0.4`。部署时应按 [官方 SDK 安装与兼容说明](https://milvus.io/docs/install-pymilvus.md) 选择匹配服务端，记录准确镜像版本并完成连接、集合创建、写入、索引加载、检索和过滤测试。首期不用 `milvus-lite`，也不默认安装本地嵌入模型的 Torch / sentence-transformers。

## 5. 前端依赖

已有 Vue 3 + JavaScript 工程。依赖见 [package.json](../prototype/web/package.json)，确切版本见 [package-lock.json](../prototype/web/package-lock.json)。锁文件中 Vite 的 Node.js 要求为 `^20.19.0 || >=22.12.0`，本机此前使用 Node.js 24。

```powershell
Set-Location D:\PythonProject\edu_rag\prototype\web
node --version
npm.cmd ci
npm.cmd run build
```

`ci` 按锁文件重新安装前端依赖。构建产物位于 `dist/`。Vue Router、Pinia、Element Plus、Lucide、markdown-it、KaTeX 和 DOMPurify 均通过 npm 安装。详见[启动和联调步骤](../prototype/web/README.md)。
