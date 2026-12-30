# Nginx 五批灰度切流与 ≤5 分钟回滚 SOP（v1.0）

> **关联设计**：[data-ownership-and-state-machines.md](data-ownership-and-state-machines.md) · [internal-auth-and-streams-spec.md](internal-auth-and-streams-spec.md)  
> **切流铁律**：每个业务域在任一时刻**只能存在一个权威写入方**，严禁新旧服务同时向同一业务表写入。

---

## 一、Nginx 统一入口配置模板

在生产/联调网关中配置以下 `upstream` 与公共转发规则，所有 `/api/v1/` 请求经 Nginx 按路由精准分流：

```nginx
upstream edu_rag_java {
    server java-backend:8080 max_fails=3 fail_timeout=10s;
    keepalive 64;
}

upstream edu_rag_fastapi_legacy {
    server api:8900 max_fails=3 fail_timeout=10s;
    keepalive 32;
}

map $http_x_trace_id $req_trace_id {
    default $http_x_trace_id;
    ""      $request_id;
}

server {
    listen 8901;
    client_max_body_size 120m; # 预留大教材 PDF 流式上传空间

    # 公共代理头（透传 Cookie、CSRF、幂等键、trace_id 与 SSE 游标）
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Trace-Id $req_trace_id;
    proxy_set_header X-Request-Id $request_id;
    proxy_set_header Cookie $http_cookie;
    proxy_set_header X-CSRF-Token $http_x_csrf_token;
    proxy_set_header Idempotency-Key $http_idempotency_key;
    proxy_set_header Last-Event-ID $http_last_event_id;

    # 默认指向旧版，逐批切换为 edu_rag_java
    location /api/v1/ {
        proxy_pass http://edu_rag_fastapi_legacy;
    }

    # SSE 专属规则（Batch 4 切换至 edu_rag_java 时启用）
    location = /api/v1/events {
        proxy_pass http://edu_rag_fastapi_legacy; # Batch 4 改为 http://edu_rag_java
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        chunked_transfer_encoding on;
    }
}
```

---

## 二、五批灰度切流执行表

| 批次 | 切流路由范围 | 后台进程协同动作（防双写） | 观察期 | 放行监控阈值 | 责任角色 |
| :---: | --- | --- | :---: | --- | --- |
| **Batch 1**<br>只读探测 | `/api/v1/health/*`、`/api/v1/subjects`、`/api/v1/auth/subjects`、`/api/v1/admin/agent-logs*`、`/api/v1/admin/metrics`、`/api/v1/admin/user-logs` | 无（纯只读） | **24h** | 5xx = 0%，P95 ≤ 旧版 120% | 后端 + 运维 |
| **Batch 2**<br>认证与账号 | `/api/v1/auth/*`、`/api/v1/me*`、`/api/v1/admin/users*`、`/api/v1/admin/registrations/*`、`/api/v1/admin/invitations/*`、`/api/v1/admin/subjects*`、`/api/v1/admin/log-exports/*` | 停用旧端定时清理 `account_sessions`/`export_files` 任务，改由 Java `@Scheduled` 接管 | **24h** | 登录/改密/CSRF 成功率 100%，无 401/403 异常激增 | 后端 + 安全复核 |
| **Batch 3**<br>教师接管域 | `/api/v1/handoffs*` | 停用旧 Python `reconciler` 中 `handoff_claims` 过期释放逻辑，改由 Java `@Scheduled` 接管 | **24h** | 并发认领无冲突异常，学生侧状态实时同步 | 后端 + 教师代表 |
| **Batch 4**<br>问答主链路与 SSE | `/api/v1/sessions*`、`/api/v1/generations/*`、`/api/v1/messages/*`、`/api/v1/events` | **维护窗口内原子切换**：排空旧 `qa:demo:v1:stream:*` 在途任务 → 停旧 `dispatcher`/`worker`/`reconciler` → 启 Java Outbox Dispatcher/Result Consumer/Reconciler 与新 Python `agent-worker`（`qa:v1:`） | **48h** | 重复消息 = 0，`stale_execution` 误写 = 0，SSE 断连率 < 0.5%，AI 评测不低于基线 | 全员协同 |
| **Batch 5**<br>教材知识库 | `/api/v1/admin/knowledge/*` | **维护窗口内原子切换**：确认无 `queued`/`running` 教材任务 → 停旧 `kb-worker` → 启 Java 知识库协调与无 MySQL 凭证的新 Python `kb-ingest-worker` | **48h** | 上传/解析/预览/发布/回滚全通，Milvus `chunk_id` 与 MySQL 100% 一致 | 后端 + AI + 管理员 |

### 每批切换前通用前置检查
1. 目标批次 Java 单元/集成/契约测试全部通过；
2. 已确认 MySQL 当日快照备份存在且 `Flyway` 迁移为纯向后兼容；
3. 准备好上一批次对应的 Nginx 回滚配置副本（`nginx.conf.bak.batchN`）。

---

## 三、≤5 分钟快速回滚 SOP

### 3.1 强制回滚触发红线（命中任一条立即回滚）
- 核心登录/提问/教师回复接口 **5xx 错误率 > 1%** 持续 2 分钟；
- 出现 **401/403 异常激增**（Argon2id/Cookie/CSRF 兼容异常）；
- 监控或对账发现 **重复消息、迟到结果覆盖、跨会话串数据**（零容忍）；
- SSE 出现大面积断连或前端无法收到 `message.completed`；
- 问答端到端 **P95 延迟较基线恶化 > 50%** 且 15 分钟内无法定位缓解。

### 3.2 分钟级回滚操作步骤

| 时间窗口 | 操作内容 | 命令 / 验证动作 |
| :---: | --- | --- |
| **T+0 ~ 1 min** | **切回流量入口** | `cp nginx.conf.bak.batchN nginx.conf && nginx -t && nginx -s reload`，立即停止新流量进入 Java 对应批次 |
| **T+1 ~ 3 min** | **恢复后台单一写入方**（Batch 3/4/5 适用） | 停止对应 Java 后台任务开关/容器 → 重新拉起旧 Python `dispatcher`/`worker`/`reconciler`/`kb-worker`（保持零双写） |
| **T+3 ~ 5 min** | **收敛在途状态与探活** | 执行下方对账 SQL 检查悬挂在 `running` 的任务；探测 `GET /api/v1/health/ready` 与关键冒烟路径（登录 + 提问 + 查教师队列） |
| **T+5 min 后** | **保留现场与复盘** | 导出异常时段 Java/Python 日志与 `trace_id` 样本，修复并在测试环境复现验证后再重排切流 |

> **DDL 兼容保证**：因 Flyway V2 仅新增可空列与新索引，回滚至旧 FastAPI 时**无需执行任何回滚 DDL**。

---

## 四、切流与回滚核心对账 SQL（5 条必跑）

```sql
-- 1. 用户、启用学科与教师授权计数核对
SELECT 'users_active' AS item, COUNT(*) AS cnt FROM users WHERE status = 'active'
UNION ALL SELECT 'subjects_enabled', COUNT(*) FROM subjects WHERE enabled = 1
UNION ALL SELECT 'teacher_subjects', COUNT(*) FROM teacher_subjects;

-- 2. 会话消息序号完整性与最大 seq 对齐检查（期望返回 0 行）
SELECT s.id, s.seq AS session_seq, COALESCE(MAX(m.seq), 0) AS max_msg_seq
FROM sessions s
LEFT JOIN messages m ON m.session_id = s.id
GROUP BY s.id, s.seq
HAVING s.seq < COALESCE(MAX(m.seq), 0);

-- 3. 悬挂生成任务与人工接管互斥检查（期望无长期超租约任务 & 互斥违规为 0 行）
SELECT id, active_generation_id, active_handoff_id
FROM sessions
WHERE active_generation_id IS NOT NULL AND active_handoff_id IS NOT NULL;

SELECT g.id, g.status, t.state, t.lease_until
FROM generations g
JOIN task_jobs t ON t.generation_id = g.id
WHERE g.status IN ('queued', 'running', 'retry_wait')
  AND (t.lease_until < UTC_TIMESTAMP(6) OR g.deadline < UTC_TIMESTAMP(6));

-- 4. 已发布教材与分片一致性核对
SELECT b.id AS document_id, b.subject_id, b.active, j.title, j.index_build_id,
       (SELECT COUNT(*) FROM kb_chunks k WHERE k.job_id = b.active) AS chunk_count
FROM kb_books b
JOIN knowledge_ingest_jobs j ON j.id = b.active
WHERE j.status = 'published'
ORDER BY b.subject_id, j.title;

-- 5. 死信与失败原因汇总（按窗口对比切流前后差异）
SELECT status, COALESCE(reason_code, 'none') AS reason_code, COUNT(*) AS total
FROM generations
GROUP BY status, reason_code
ORDER BY total DESC;
```
