# 阶段 0：基线冻结与环境备份验收报告

> **完成日期**：2026-12-24  
> **基线 Git Tag**：`pre-java-migration-v1`（指向 commit `89ffa7a`）  
> **所属计划**：[java-backend-migration-task-checklist.md](../java-backend-migration-task-checklist.md)（S0-1、S0-2、S0-R）

---

## 一、交付物清单与核验结果

| 交付物 | 路径 | 核验数据 / 结果 |
| --- | --- | --- |
| Git 基线标签 | Tag `pre-java-migration-v1` | 已创建带注释标签，锚定迁移前 Python 完整状态 |
| MySQL 真实结构 DDL | [mysql_schema_actual.sql](mysql_schema_actual.sql) | 23,236 字节，共 **36 张表**；已复核包含 `password.py` 动态扩展的 `users`（`username`/`password_hash`/`must_change_password` 等）及 `account_sessions` 表 |
| MySQL 全量数据备份 | `.tmp/migration-baseline/mysql_full_backup.sql`（已由 `.gitignore` 忽略，不入库） | 1,207,447 字节（~1.2 MB） |
| 备份恢复演练 | 临时库 `qa_baseline_verify`（演练后已清理） | **恢复成功（`RESTORE_VERIFY_OK`）**：36 张表、6 个用户、637 条 `kb_chunks`、342 条 `messages` 全部还原无报错 |
| Milvus 与知识库清单 | [milvus_manifest.json](milvus_manifest.json) | 集合 `qa_demo_chunks_qwen3_06b_dim1024_v1_build_001`（`row_count=637`），已发布 **16 册 / 630 分片**（含 15 册语数外知识库 + 1 册样章），与 MySQL 核对一致 |
| OpenAPI 接口快照 | [openapi_baseline.json](openapi_baseline.json) | 从运行中 `http://127.0.0.1:8901/openapi.json` 导出，共 **52 个路径**（35,573 字节） |
| 错误码与 SSE 基线 | [api_errors_and_sse_baseline.md](api_errors_and_sse_baseline.md) | 冻结全量 **48 项错误码**与 **12 类 SSE 事件** |
| AI 固定回归评测集 | [ai_golden_eval_v1.json](ai_golden_eval_v1.json) | 共 **36 条用例**，覆盖语数外首问、多轮追问、换题、缺题干、指定教材页码、跨学科通用问答、校务/人工转接、防误转与越权边界 |
| 后端单元测试基线 | `prototype/api/tests/test_*.py` | `D:\conda\envs\edu_rag\python.exe -m unittest discover -s tests`：**70 / 70 全部通过**（`OK`，耗时 57.2s） |

---

## 二、S0-R 审查结论（Go/No-Go）

- **DDL 完整性**：✅ 通过（确认包含所有动态建表/加列结果，可直接作为阶段 2 Flyway `V1__baseline.sql` 蓝本）。
- **备份可恢复性**：✅ 通过（已在独立临时库完整导入并抽查核心表行数，演练后已删除临时库）。
- **敏感数据隔离**：✅ 通过（含用户密码哈希的全量 SQL 备份仅存于 `.gitignore` 忽略的 `.tmp/migration-baseline/`，未纳入版本库）。
- **契约与评测覆盖度**：✅ 通过（52 路径 OpenAPI、48 错误码、12 类 SSE、36 条评测用例与 70 项基线单测全部齐备）。

**门禁结论**：**阶段 0 验收通过（GO）**，具备进入 **阶段 1（契约设计与评审定稿）** 的全部前置条件。
