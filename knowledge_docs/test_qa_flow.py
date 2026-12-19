"""学生/教师双视角完整问答测试（真实检索模式）。

使用：python knowledge_docs/test_qa_flow.py
前置：服务 /health/ready 返回 ready，且知识库已导入发布。

输出：knowledge_docs/QA_TEST_REPORT.md（含每条用例的实际响应证据）
账号：优先 ~/.edu_rag/qa-accounts.json；否则用初始密码登录并改密后回写。
"""
import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import httpx

BASE = os.getenv("QA_TEST_URL", "http://127.0.0.1:8901/api/v1")
HERE = Path(__file__).resolve().parent
STORE = Path.home() / ".edu_rag" / "qa-accounts.json"
INITIAL = Path.home() / ".edu_rag" / "initial-accounts.json"
RESULTS = []


def record(case, ok, evidence=""):
    RESULTS.append(dict(case=case, ok=bool(ok), evidence=str(evidence)[:600]))
    print(f"[{'PASS' if ok else 'FAIL'}] {case} :: {str(evidence)[:220]}")
    return ok


def load_passwords():
    saved = json.loads(STORE.read_text(encoding="utf8")) if STORE.exists() else {}
    initial = json.loads(INITIAL.read_text(encoding="utf8")) if INITIAL.exists() else {}
    return saved, initial


def signin(user, password):
    c = httpx.Client(base_url=BASE, timeout=60, trust_env=False)
    r = c.post("auth/sign-in", json={"username": user, "password": password})
    r.raise_for_status()
    data = r.json()
    c.headers["X-CSRF-Token"] = data["csrf_token"]
    return c, data


def ensure(user, saved, initial):
    """登录，首次登录强制改密则改为固定新密码并持久化。"""
    password = os.getenv(f"QA_PASSWORD_{user.upper()}") or saved.get(user) or initial.get(user)
    if not password:
        raise SystemExit(f"缺少 {user} 密码")
    c, profile = signin(user, password)
    if profile.get("must_change_password"):
        new = uuid.uuid4().hex
        r = c.post("auth/change-password",
                   json={"current_password": password, "new_password": new})
        r.raise_for_status()
        saved[user] = new
        STORE.write_text(json.dumps(saved, indent=2), encoding="utf8")
        c.close()
        c, profile = signin(user, new)
        print(f"{user} 首次改密完成")
    return c, profile


def wait_generation(c, gid, timeout=180):
    for _ in range(timeout * 2):
        g = c.get(f"generations/{gid}").json()
        if g.get("status") not in ("queued", "running", "retry_wait"):
            return g
        time.sleep(0.5)
    return {"status": "TIMEOUT"}


def ask(c, sid, revision, message, subject_ids=None, timeout=180):
    body = dict(message=message, response_mode="normal", expected_revision=revision,
                subject_ids=subject_ids or [])
    r = c.post(f"sessions/{sid}/generations", json=body,
               headers={"Idempotency-Key": uuid.uuid4().hex})
    if r.status_code not in (200, 202):
        return {"status": f"HTTP_{r.status_code}", "body": r.text[:300]}
    data = r.json()
    gid = data.get("generation_id")
    if not gid:
        return {"status": "NO_GENERATION_ID", "body": data}
    return wait_generation(c, gid, timeout)


def citations_of(c, sid, message_id):
    r = c.get(f"sessions/{sid}/messages", params={"limit": 30})
    if r.status_code != 200:
        return []
    items = r.json().get("items", [])
    out = []
    for m in items:
        if m.get("id") != message_id:
            continue
        raw = m.get("citations")
        if raw:
            try:
                parsed = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(parsed, list):
                    out.extend(parsed)
            except (ValueError, TypeError):
                out.append(raw)
    return out


def main():
    saved, initial = load_passwords()
    health = httpx.get(BASE.replace("/api/v1", "") + "/api/v1/health/ready",
                       timeout=10, trust_env=False)
    if health.status_code != 200:
        print(f"服务未就绪: {health.status_code} {health.text[:200]}")
        return 2
    record("服务健康检查 /health/ready", True, health.text.strip())

    s, sp = ensure("student", saved, initial)
    record("学生登录与身份", sp["role"] == "student", {"id": sp["id"], "role": sp["role"]})

    subjects = s.get("subjects").json()["items"]
    ids = {x["id"] for x in subjects}
    record("三科均已启用", {"math", "chinese", "english"}.issubset(ids),
           [{"id": x["id"], "enabled": x.get("enabled")} for x in subjects])

    # 越权检查（学生不应能访问管理员接口）
    r = s.get("admin/knowledge/documents")
    record("学生越权访问管理接口被拒", r.status_code in (401, 403),
           f"HTTP {r.status_code} {r.text[:150]}")

    cases = [
        ("math", "数学归纳法的一般步骤是什么？请分两步说明。", "它和完全归纳法有什么区别？"),
        ("chinese", "文言文中『之』字常见的用法有哪些？请举例。", "《岳阳楼记》中『先天下之忧而忧』的下一句是什么？"),
        ("english", "现在完成时和一般过去时的核心区别是什么？", "请各造一个例句并说明时态判断依据。"),
    ]
    last_sid = None
    for subject, q1, q2 in cases:
        r = s.post("sessions", json={"title": f"QA测试-{subject}", "subject_ids": [subject]})
        if r.status_code != 201:
            record(f"[{subject}] 创建会话", False, f"HTTP {r.status_code} {r.text[:200]}")
            continue
        sess = r.json()
        sid, rev = sess["id"], sess["revision"]
        last_sid = sid
        record(f"[{subject}] 创建会话", True, f"id={sid} revision={rev} subjects={sess.get('subjects')}")

        g = ask(s, sid, rev, q1)
        ok = g.get("status") == "completed" and bool(g.get("answer")) and g.get("mode") == "openai_compatible" and g.get("answer_kind") == "textbook"
        record(f"[{subject}] 首问命中知识库并生成答案", ok,
               f"status={g.get('status')} mode={g.get('mode')} kind={g.get('answer_kind')} "
               f"answer={(g.get('answer') or g.get('body') or '')[:300]}")
        cits = citations_of(s, sid, g.get("assistant_message_id"))
        record(f"[{subject}] 答案附带知识库引用", len(cits) > 0,
               f"citations={len(cits)} 样例={cits[:2]}")

        g2 = ask(s, sid, rev, q2)
        ok2 = g2.get("status") == "completed" and bool(g2.get("answer")) and g2.get("answer_kind") in ("textbook", "general")
        record(f"[{subject}] 多轮追问（上下文）", ok2,
               f"status={g2.get('status')} answer={(g2.get('answer') or '')[:300]}")

    # 边界：知识库外的超纲问题
    if last_sid:
        g = ask(s, last_sid, rev, "请详细讲解量子纠缠的贝尔不等式实验装置。")
        record("[边界] 超纲问题的处理", bool(g.get("handoff_id")) or (g.get("status") == "completed" and bool(g.get("answer")) and g.get("answer_kind") in ("clarify", "general")),
               f"status={g.get('status')} kind={g.get('answer_kind')} "
               f"handoff={g.get('handoff_id')} answer={(g.get('answer') or '')[:220]}")

    if not last_sid:
        raise RuntimeError("未创建成功任何测试会话，无法验证转人工")

    # 学生主动请求教师介入
    r = s.post(f"sessions/{last_sid}/handoffs", headers={"Idempotency-Key": uuid.uuid4().hex})
    record("[学生] 主动请求教师介入", r.status_code in (200, 201, 202),
           f"HTTP {r.status_code} {r.text[:250]}")
    handoff_id = r.json().get("id") if r.status_code in (200, 201, 202) else None

    # 教师视角
    t, tp = ensure(os.getenv("QA_TEACHER_USERNAME", "teacher"), saved, initial)
    record("教师登录与身份", tp["role"] == "teacher", {"id": tp["id"], "role": tp["role"]})
    listing = t.get("handoffs", params={"status": "pending"})
    items = listing.json().get("items", []) if listing.status_code == 200 else []
    record("[教师] 待接任务列表", listing.status_code == 200 and len(items) > 0,
           f"HTTP {listing.status_code} count={len(items)} ids={[x['id'] for x in items][:5]}")

    if handoff_id:
        detail = t.get(f"handoffs/{handoff_id}")
        record("[教师] 查看任务详情与对话上下文", detail.status_code == 200,
               f"HTTP {detail.status_code} messages={len(detail.json().get('messages', []))}")

        r = t.post(f"handoffs/{handoff_id}/claim")
        record("[教师] 认领任务", r.status_code in (200, 204),
               f"HTTP {r.status_code} {r.text[:200]}")

        rev = detail.json().get("revision") if detail.status_code == 200 else 1
        r = t.post(f"handoffs/{handoff_id}/replies",
                   headers={"Idempotency-Key": uuid.uuid4().hex},
                   json={"content": "老师补充：这个知识点建议结合课本例题再练一遍，注意归纳步骤的完整性。",
                         "expected_revision": rev})
        record("[教师] 回复学生", r.status_code in (200, 201, 204),
               f"HTTP {r.status_code} {r.text[:200]}")

        r = t.post(f"handoffs/{handoff_id}/resolve")
        record("[教师] 标记解决", r.status_code in (200, 204),
               f"HTTP {r.status_code} {r.text[:200]}")

        hs = s.get("handoffs")
        match = [x for x in hs.json().get("items", []) if x["id"] == handoff_id]
        record("[学生] 侧可见任务最终状态", bool(match) and match[0]["status"] == "resolved",
               f"status={match[0]['status'] if match else 'NOT_FOUND'}")
    else:
        record("[教师] 转人工任务流转", False, "未取得 handoff_id，跳过后续用例")

    s.post("auth/sign-out")
    t.post("auth/sign-out")
    s.close()
    t.close()

    return write_report()


def write_report():
    passed = sum(1 for x in RESULTS if x["ok"])
    lines = ["# 学生/教师双视角问答测试记录", "",
             f"- 执行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
             f"- 目标：{BASE}",
             f"- 结果：{passed}/{len(RESULTS)} 通过", "",
             "| # | 用例 | 结果 | 证据 |", "|---|---|---|---|"]
    for i, x in enumerate(RESULTS, 1):
        ev = str(x["evidence"]).replace("|", "\\|").replace("\n", " ")[:400]
        lines.append(f"| {i} | {x['case']} | {'PASS' if x['ok'] else 'FAIL'} | {ev} |")
    out = HERE / "QA_TEST_REPORT.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf8")
    print(f"\n结果 {passed}/{len(RESULTS)}，报告写入 {out}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    try:
        result = main()
    except Exception as error:
        record("执行中断", False, f"{type(error).__name__}: {error}")
        result = write_report()
    raise SystemExit(result)
