# 阶段 1：契约设计与评审定稿验收报告（S1-R）

> **完成日期**：2026-12-29  
> **所属计划**：[java-backend-migration-task-checklist.md](../../java-backend-migration-task-checklist.md)（S1-1、S1-2、S1-3、S1-R）  
> **对应需求**：[知问学堂后端Java化改造需求说明.md](../../知问学堂后端Java化改造需求说明.md) 第 6、7、8、9、12 节

---

## 一、阶段 1 交付物清单

| 任务 | 交付物 | 核心内容 |
| :---: | --- | --- |
| S1-1 | [agent-task-request.schema.json](agent-task-request.schema.json) | 问答任务请求 JSON Schema（Draft 2020-12，`additionalProperties: false`） |
| S1-1 | [agent-task-result.schema.json](agent-task-result.schema.json) | 问答任务结果 JSON Schema（含 17 项标准 `reason_code`、`route_meta`、`metrics`、`trace_events`） |
| S1-1 | [kb-ingest-task.schema.json](kb-ingest-task.schema.json) | 教材解析与向量入库任务 JSON Schema（MinIO `s3://` 存储路径） |
| S1-1 | [kb-ingest-result.schema.json](kb-ingest-result.schema.json) | 教材入库结果 JSON Schema（支持 `inline`/`object_uri` 双模式与页级告警） |
| S1-1 | [internal-agent-openapi.json](internal-agent-openapi.json) | Python 内部控制面 OpenAPI 3.1.0 规范（仅内网 `:8910`） |
| S1-1 | [internal-auth-and-streams-spec.md](internal-auth-and-streams-spec.md) | HMAC-SHA256 签名、防重放、双密钥轮换、4 条 Streams 队列、毒丸与 Redis ACL 规范 |
| S1-1 | `examples/*.sample.json`（6 份） | 问答请求、教材命中、转教师、失败、教材任务与结果完整示例 |
| S1-2 | [data-ownership-and-state-machines.md](data-ownership-and-state-machines.md) | 全量 60 接口映射、36 张真实 MySQL 表读写矩阵、Flyway V1/V2 策略、4 大状态机与 3 条并发时序图 |
| S1-3 | [cutover-and-rollback-sop.md](cutover-and-rollback-sop.md) | Nginx 统一入口配置模板、5 批灰度切流与后台进程协同表、≤5 分钟回滚 SOP 与 5 条对账 SQL |

---

## 二、自动化校验结果

使用 `D:\conda\envs\edu_rag\python.exe` 执行契约与覆盖率自动化核验，结果如下：

- **JSON 语法合法性**：✅ `11 / 11` 个 Schema、OpenAPI 与示例文件通过。
- **正向示例严格校验（Pydantic v2 `strict=True, extra="forbid"`）**：✅ `6 / 6` 全部通过（含 ISO-8601 UTC 时间格式校验）。
- **反向非法载荷拦截**：✅ `5 / 5` 全部被正确拒绝（缺 `execution_token`、`revision=0`、多余字段、非法 `reason_code`、非 `s3://` URI）。
- **数据库表覆盖率**：✅ **`36 / 36`（100%）** 与阶段 0 `mysql_schema_actual.sql` 精确对齐。
- **HTTP 接口覆盖率**：✅ **`60 / 60`（100%）** 与阶段 0 `openapi_baseline.json` 精确对齐。
- **文档相对链接检查**：✅ **`Broken links: 0`**。
- **代码红线检查**：✅ `prototype/` 下现有前后端源码 **0 修改**。

---

## 三、对照需求文档第 12 节评审重点核验

| 评审重点 | 核验结论 | 对应设计锚点 |
| --- | :---: | --- |
| Java 与 Python 职责清晰，避免重复业务写入 | ✅ 通过 | 阶段 4 后全部 36 张 MySQL 表 Python 均为“无权限”，去除 MySQL 凭证；Batch 3/4/5 后台 `dispatcher`/`reconciler`/`kb-worker` 维护窗口原子切换 |
| 任务、会话 `revision`、取消、重试与迟到结果处理 | ✅ 通过 | `data-ownership-and-state-machines.md` 第 4、5 节三重校验（`revision` + `active_generation_id` + `execution_token`）与状态机 |
| 登录、权限、SSE 与教师流程兼容 | ✅ 通过 | 保留 `qa_session` / Argon2id / CSRF / `Idempotency-Key` / 12 类 SSE 事件，对外 `stage` 枚举不暴露 LangGraph 私有节点名 |
| 数据迁移与回滚可执行、有对账证据 | ✅ 通过 | Flyway V1 源自真实运行库 DDL，V2 只增可空列/索引向后兼容；`cutover-and-rollback-sop.md` 附 ≤5 分钟回滚步骤与 5 条必跑对账 SQL |
| Agent 失败区分模型、检索、格式与业务冲突 | ✅ 通过 | `agent-task-result.schema.json` 冻结 17 项细分 `reason_code`（含 `llm_timeout`/`llm_rate_limited`/`llm_output_invalid`/`retrieval_unavailable`/`citation_invalid`/`stale_execution`） |
| 控制架构复杂度，避免多余微服务治理组件 | ✅ 通过 | Spring Boot 模块化单体 + Nginx + 现有 MySQL/Redis/Milvus/MinIO，零新增中间件 |

---

## 四、自审发现并闭环的关键设计细节

1. **大教材分片防 Redis Stream 阻塞**：`KbIngestResult` 引入 `chunks_delivery_mode`（`inline` ≤64KB / `object_uri` 写入 MinIO 清单 + SHA-256），避免数百页 PDF 撑爆 Redis 内存与消费延迟。
2. **后台任务切换防双写**：Batch 3/4/5 切流表中明确了旧 Python `reconciler`/`dispatcher`/`worker`/`kb-worker` 的停启顺序与队列排空要求，避免 HTTP 切了但后台进程双端抢锁。
3. **老会话历史污染防护**：在 `AgentTaskRequest.options` 中显式增加 `require_material_strict` 字段，由 Java 基于当前原话是否命中指定教材/页码/私有校务计算，杜绝历史回复带偏新题判定。
4. **可观测性补齐**：Flyway V2 预留 `trace_id`、`prompt_tokens`、`completion_tokens`、`chat_model`、`verifier_model` 与 `route_meta`，为后续成本与评测看板打好底座。
5. **内部通信防重放与密钥轮换**：HMAC 规范串覆盖 Method、Path+Query、Timestamp、Nonce、Body SHA-256，结合 Redis `SET NX EX 120` 与 `ACTIVE`/`PREVIOUS` 双密钥平滑轮换。

---

## 五、门禁结论

**阶段 1 评审结论：GO（通过）**。所有契约 Schema、映射矩阵、状态机、切流与回滚 SOP 均已定稿并通过自动化校验，具备进入 **阶段 2（S2-1 初始化 Spring Boot 工程骨架）** 的全部前置条件。
