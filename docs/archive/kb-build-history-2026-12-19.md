# 知识库构建与早期故障排查归档（2026-12-19）

> **历史归档说明**：本文合并原 `项目进度与问题总结.md` 与 `项目问题修复与实施方案.md`，记录 2026-12-19 语数外 15 册知识库构建期间的调研、服务故障排查及首轮验收快照。
> - 原《项目进度与问题总结.md》中关于“网络 IP 错乱”的判断**已证实有误**，真实根因为 **`dockerd` 被 systemd 停止**。
> - 第 4 节记录的 5 项遗留代码问题已在后续迭代中修复并升级模型，最新状态请见[Agent 路由案例、执行排查与优化记录](../agent-routing-and-troubleshooting.md)与[架构演进与迭代计划](../architecture-roadmap.md)。

---

## 1. 任务目标与系统调研结论

以中学教师视角，为语文、数学、英语三门主科构建结构化知识库体系并完成学生/教师双视角测试。

- **完整导入链路**：管理员上传 → `kb-worker` 解析/向量化 → 预览 → 审核发布 → 学生按学科提问。
- **分片规则**（`app/services/textbook.py`）：
  - `## 第N章` / `#` 标题 → 开启新章节分片；
  - `【定义】【定理】【知识点】【例题】` → 开启新知识块；
  - 单块上限 800 字符；`$...$` 表示行内公式。
- **账号体系**：预置 `student / student2 / teacher（三科）/ teacher2（仅数学）/ admin`；初始密码表 `~/.edu_rag/initial-accounts.json`；首次登录需改密（≥10 字符）。

### 1.1 15 册语数外知识文档与自动化脚本

存放于 `knowledge_docs/`，均通过项目分片器本地验证（共 624 分片、最大 442 字符、无解析错误），内容核对人教版教材目录与《义务教育课程标准（2022 年版）》。

| 学科 | 册数 | 分册 | 分片数 |
| --- | --- | --- | --- |
| 数学 | 7 | 数与式 / 方程与不等式 / 函数与图象 / 图形与几何 / 圆与相似三角函数 / 统计与概率 / 高中核心专题（含数学归纳法） | 276 |
| 语文 | 4 | 积累与运用 / 文言文阅读 / 古诗词鉴赏（含课标 60 篇必背）/ 现代文阅读与写作 | 163 |
| 英语 | 4 | 词法 / 时态语态与句法 / 词汇辨析与情景交际 / 高中语法进阶 | 165 |

自动化脚本：
- `knowledge_docs/import_knowledge.py`：登录管理员（处理首次改密）→ 上传 15 册 → 轮询解析状态 → 抽检分片 → 审核发布。
- `knowledge_docs/test_qa_flow.py`：学生登录 → 三科提问 → 引用校验 → 多轮追问 → 超纲边界 → 越权拦截 → 主动转人工；教师登录 → 待接列表 → 认领 → 回复 → 标记解决；生成 `QA_TEST_REPORT.md`。

---

## 2. Milvus 退出故障根因纠正

| 项目 | 早期误判（已作废） | 实际核查结论 |
| --- | --- | --- |
| Milvus 反复退出 | 多套 compose 项目名混用导致 `milvus` 网络子网错乱 | **`dockerd` 被 systemd 停止**，日志出现 `daemonShuttingDown=true`；etcd/minio 退出码 0、standalone 255，OOMKilled 均为 false |
| 数据卷 | 需要 `down -v` 重建 | **沿用原网络和数据即可成功启动**，三个 Milvus 服务通过健康检查、API 返回 `ready` |
| 修复方式 | 重建网络 + 数据卷 | 固定项目名 `edu-rag-milvus`、加 `unless-stopped`、standalone 等待 etcd/minio `service_healthy` |

**教训**：排查容器退出时应先读 `journalctl` 的 Docker/systemd 关机记录，再看容器日志，不能因未抓到外部 kill 事件就断定容器自行退出。

### 2.1 当日已落地修复

1. **`deploy/milvus/compose.yaml`**：增加 `name: edu-rag-milvus`；三件套加 `restart: unless-stopped`；standalone 的 `depends_on` 从 `service_started` 改为 `service_healthy`。
2. **`app/agents/policy.py`**：新增矛盾分类修正（`intent=clarify + can_answer_independently=true + suggested_action=general_answer` 且无资料依赖/缺失条件时改为 `intent=course`），补充追问词 `它/这两者/二者/两者(和|与|的)`。
3. **`app/agents/prompts.py`**：约束分类不要输出矛盾三元组。
4. **`app/tests/test_context_and_format.py`**：新增追问边界与矛盾决策回归测试。
5. **脚本加固**：`import_knowledge.py`（上传失败报错、按真实时间截止、查 HTTP 状态、密码优先环境变量）；`test_qa_flow.py`（修复 `items` 解包、教师回复 `Idempotency-Key`、边界 `revision`、异常中断仍出报告）。

---

## 3. 首轮真实验收结果（16 / 25 通过）

验收报告：`knowledge_docs/QA_TEST_REPORT.md`（2026-12-19 17:44），15 册均 `index_ready + published`，后端测试 65 项 + 25 子测试通过。

- **通过（16 项）**：服务健康检查、学生登录、三科启用、越权拦截、三科会话创建、英语多轮追问、学生转人工、教师登录/待接列表/详情/认领/回复/解决、学生侧确认 `resolved`。
- **失败（9 项）**：

| # | 用例 | 实际结果 |
| --- | --- | --- |
| 6-8 | 数学首问 + 引用 + 多轮 | `handed_off`（转人工）；引用 0；多轮 `HTTP 409`（`SESSION_BUSY`） |
| 10-12 | 语文首问 + 引用 + 多轮 | `failed`（审核节点 `InvalidProviderResponse`）；引用 0；多轮返回“请补充教材书名页码” |
| 14-15 | 英语首问 + 引用 | `failed`；引用 0 |
| 17 | 超纲问题 | `failed` |

---

## 4. 当时记录的 5 项遗留问题（后续已修复）

| # | 问题 | 当时代码状态 |
| --- | --- | --- |
| 1 | 语文/英语首问及超纲的审核节点两次 `InvalidProviderResponse` | `llm_model.py` 未记录 `finish_reason` 实际值/响应长度/字段类型 |
| 2 | 数学首问本地 `verify_answer` 被拒后转人工，原因未拆分 | `nodes.py` 将引用、控制字符、承诺话术、URL 混在一个 `if` 中 |
| 3 | 数学转人工后后续返回 `SESSION_BUSY` | 属会话状态约束，非 bug |
| 4 | 语文通用用法/诗文补句误判为“需教材页码” | `policy.py` 的 `MATERIAL` 正则含“文中”宽匹配 |
| 5 | 英语首轮 `question_type` 枚举错误 | 分类输出解析失败时未加字段约束重试 |

---

## 5. 环境踩坑备忘

| 坑 | 说明 |
| --- | --- |
| Windows 侧无 docker CLI | 一切 docker 命令须走 `wsl -d Ubuntu-24.04 -u root -- docker ...` |
| compose 工作目录歧义 | WSL 内可用 `--project-directory /mnt/d/PythonProject/edu_rag` 显式指定 |
| 项目名污染 | 曾混用 `milvus` / `edu-rag-milvus`，现已固定为 `edu-rag-milvus` |
| MySQL/Redis 无宿主机端口映射 | 默认只能通过 `8901` API 或容器内访问 |
| WSL2 自动休眠 | 需前台保持 WSL 会话（如 `sleep infinity`），详见[部署与配置指南](../deployment-and-config.md) |
