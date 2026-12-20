# 运行配置与硅基流动

从[环境模板](../.env.example)复制出根目录 `.env`，按[部署步骤](backend-deployment.md)填写数据库密码等本地配置。模板中的变量包含预留项，实际行为以应用读取的配置为准。密钥只保存在后端环境中，勿放入前端源码、截图或提交记录。

## 选择答疑模式

| 用途 | MODEL_PROVIDER | RETRIEVAL_PROVIDER | EMBEDDING_PROVIDER |
| --- | --- | --- | --- |
| 内置样例 | mock | mock | mock |
| 真实聊天模型配合模拟检索 | openai_compatible | mock | mock |
| 导入自己的教材并检索 | openai_compatible | milvus | openai_compatible |

使用真实模型时在本地设置 `SILICONFLOW_API_KEY`。模板中的 `MODEL_API_KEY` 和 `EMBEDDING_API_KEY` 默认引用它。聊天和向量接口地址均为 `https://api.siliconflow.cn/v1`。聊天协议为 `chat_completions`。通过 `LLM_CHAT_MODEL` 与 `LLM_VERIFIER_MODEL` 指定生成和复核模型。模板默认使用 `Qwen/Qwen2.5-7B-Instruct` 仅作起始占位；实测联调推荐跨模型分离配置（如 `LLM_CHAT_MODEL=Qwen/Qwen2.5-32B-Instruct`、`LLM_VERIFIER_MODEL=deepseek-ai/DeepSeek-V3`），可显著降低格式重试率与自审偏见。

真实模式会将问题和相关内容交给模型服务。教材入库还会把分片发送到嵌入接口。只上传有权使用的资料。

## 调整检索与复核

- `EMBEDDING_MODEL` 和 `EMBEDDING_DIMENSION` 须匹配。变更向量空间、分片规则或维度时，按[教材说明](knowledge-base.md)新建集合并重新入库。
- `AGENT_GENERAL_ANSWER_ENABLED` 控制资料不足时能否尝试通用解答。`AGENT_MAX_CORRECTION_ATTEMPTS` 控制教材和通用答案修正次数，最多一次。
- `MODEL_MAX_RETRIES` 控制单次 Worker 执行内模型调用共享的额外尝试次数。`AGENT_TRACE_ENABLED` 控制节点记录。详见[执行记录](agent-policy-implementation.md)。

## 服务地址

[Compose](../compose.yaml) 在容器内设置 MySQL 和 Redis 主机，并清空两个连接 URL，让[存储模块](../prototype/api/app/storage.py)按分项配置组装连接。Milvus 地址覆盖为 `http://milvus-standalone:19530`。

浏览器访问 5173，Vite 代理将 `/api` 转发给本机 8901，后者映射到容器 8900。开发时可以用 `API_TARGET` 指定代理目标。修改后端配置后重新执行 Compose 的 `up -d --no-build`，并检查就绪接口。

## 连续问答与生成时间

`MEMORY_WINDOW_MESSAGES` 默认取最近 20 条已完成的师生及 AI 消息，范围 0 到 40。总字符预算由 `MEMORY_MAX_CHARS`（代码默认 8000）控制，单条上限由 `MEMORY_PER_MESSAGE_CHARS`（代码默认 2000）控制。超出单条上限时保留首尾（约 60% 开头与 40% 结尾，确保最终结论和验算不丢失）；超出总预算时整条淘汰更早的消息，避免留下残缺片段。设置为 0 可关闭历史传入。

`MODEL_DRAFT_TIMEOUT_SECONDS` 默认 38 秒，生成正文的读取超时取该值与 `MODEL_REQUEST_TIMEOUT_SECONDS` 中较大者。单次草稿输出上限由 `LLM_DRAFT_MAX_TOKENS` 控制（代码默认 2400，不超过 `LLM_MAX_TOKENS`），分类、评估与复核请求上限为 `min(LLM_MAX_TOKENS, 640)`。生成、重试和复核仍受任务截止时间约束。

> 上述 `MEMORY_MAX_CHARS`、`MEMORY_PER_MESSAGE_CHARS`、`LLM_DRAFT_MAX_TOKENS` 均已在代码中读取并提供默认值，如需覆盖可直接写入本地 `.env`。
