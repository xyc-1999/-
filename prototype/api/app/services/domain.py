import hashlib
import json

from fastapi import HTTPException

from ..storage import execute, one, rows, uid


def fail(status, code):
    raise HTTPException(status, code)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def parsed(value):
    return json.loads(value) if isinstance(value, str) else value


async def event(c, user, kind, payload):
    await execute(c, "UPDATE users SET next_event=next_event+1 WHERE id=:u", u=user)
    await execute(
        c,
        "INSERT INTO events(user_id,seq,type,payload) SELECT id,next_event,:kind,:data FROM users WHERE id=:u",
        u=user,
        kind=kind,
        data=json.dumps(payload),
    )


async def session(c, sid, owner=None):
    s = await one(
        c, "SELECT * FROM sessions WHERE id=:id AND state!='deleted' FOR UPDATE", id=sid
    )
    if not s or owner and s["owner_id"] != owner:
        fail(404, "SESSION_NOT_FOUND")
    return s


async def message(c, s, role, content, status="completed"):
    mid = uid()
    await execute(
        c,
        "UPDATE sessions SET seq=seq+1,updated_at=UTC_TIMESTAMP(6) WHERE id=:id",
        id=s["id"],
    )
    await execute(
        c,
        "INSERT INTO messages(id,session_id,revision,seq,role,content,status) SELECT :mid,id,revision,seq,:role,:content,:status FROM sessions WHERE id=:sid",
        mid=mid,
        sid=s["id"],
        role=role,
        content=content,
        status=status,
    )
    return mid


async def once(c, actor, operation, key, payload, action):
    if not key.strip() or len(key) > 255:
        fail(422, "INVALID_IDEMPOTENCY_KEY")
    args = {"a": actor, "o": operation, "k": digest(key)}
    fingerprint = digest(json.dumps(payload, sort_keys=True))
    await execute(
        c,
        "INSERT INTO idempotency_records(actor,operation,key_hash,fingerprint) VALUES(:a,:o,:k,:f) ON DUPLICATE KEY UPDATE actor=actor",
        **args,
        f=fingerprint,
    )
    row = await one(
        c,
        "SELECT fingerprint,result FROM idempotency_records WHERE actor=:a AND operation=:o AND key_hash=:k FOR UPDATE",
        **args,
    )
    if row["fingerprint"] != fingerprint:
        fail(409, "IDEMPOTENCY_CONFLICT")
    if row["result"]:
        return parsed(row["result"])
    result = await action()
    await execute(
        c,
        "UPDATE idempotency_records SET result=:r WHERE actor=:a AND operation=:o AND key_hash=:k",
        **args,
        r=json.dumps(result, default=str),
    )
    return result


async def scope(c, selected):
    if not isinstance(selected, list) or any(not isinstance(x, str) for x in selected):
        fail(422, "INVALID_SUBJECTS")
    enabled = [
        r["id"] for r in await rows(c, "SELECT id FROM subjects WHERE enabled=1")
    ]
    if set(selected) - set(enabled):
        fail(422, "SUBJECT_DISABLED")
    return list(dict.fromkeys(selected or enabled))


async def cancel(c, s):
    gid = s["active_generation_id"]
    if gid:
        await execute(c, "UPDATE generations SET status='cancelled' WHERE id=:g", g=gid)
        await execute(
            c,
            "UPDATE task_jobs SET state='cancelled',token=NULL WHERE generation_id=:g",
            g=gid,
        )
        await execute(
            c,
            "UPDATE messages m JOIN generations g ON m.id=g.assistant_message_id SET m.status='cancelled' WHERE g.id=:g",
            g=gid,
        )
        await execute(
            c, "UPDATE sessions SET active_generation_id=NULL WHERE id=:s", s=s["id"]
        )
        await event(
            c,
            s["owner_id"],
            "generation.cancelled",
            {"session_id": s["id"], "generation_id": gid, "revision": s["revision"]},
        )


def handoff_notice(reason):
    cause = {
        "school_information": "校内安排需要教师确认。",
        "no_matching_knowledge": "没有找到与问题匹配的教材内容。",
        "irrelevant": "现有资料与问题无关。",
        "insufficient_evidence": "现有资料不足以核实答案。",
        "conflicting_evidence": "检索到的资料存在矛盾。",
        "answer_verification_failed": "答案未通过复核。",
        "clarification_exhausted": "仍缺少解题条件。",
        "provider_unavailable": "答疑服务暂时不可用。",
        "model_unable_to_answer": "AI 暂时无法确认答案。",
        "student_requested": "已按你的要求转交教师。",
    }.get(reason, "")
    return cause + "问题已进入教师待接队列。"


async def transfer(c, s, subjects, reason, attempts=0, evidence=()):
    if s["active_handoff_id"]:
        return await one(
            c, "SELECT id,status FROM handoffs WHERE id=:id", id=s["active_handoff_id"]
        )
    hid = uid()
    await execute(
        c,
        "INSERT INTO handoffs(id,session_id,revision,subjects,status,reason_code) VALUES(:h,:s,:r,:subjects,'pending',:reason)",
        h=hid,
        s=s["id"],
        r=s["revision"],
        subjects=json.dumps(subjects),
        reason=reason,
    )
    await execute(
        c,
        "UPDATE sessions SET clarifications=0,active_handoff_id=:h,state='human_pending' WHERE id=:s",
        s=s["id"],
        h=hid,
    )
    trigger = await one(
        c,
        "SELECT id FROM messages WHERE session_id=:s AND revision=:r AND role='user' ORDER BY seq DESC LIMIT 1",
        s=s["id"],
        r=s["revision"],
    )
    await execute(
        c,
        "INSERT INTO handoff_context VALUES(:h,:m,:source,:n,:data)",
        h=hid,
        m=trigger["id"] if trigger else None,
        source="manual" if reason == "student_requested" else "agent",
        n=attempts,
        data=json.dumps(
            [
                {"chunk_id": e.chunk_id, "version": e.version, "title": e.title}
                for e in evidence
            ]
        ),
    )
    notice = handoff_notice(reason)
    mid = await message(c, s, "system", notice)
    await event(
        c,
        s["owner_id"],
        "handoff.updated",
        {
            "session_id": s["id"],
            "revision": s["revision"],
            "handoff_id": hid,
            "handoff_status": "pending",
            "message_id": mid,
            "notice": notice,
        },
    )
    return {"id": hid, "status": "pending"}


async def enqueue(c, s, question, subjects, original_message_id=None):
    if s["active_generation_id"]:
        fail(409, "GENERATION_IN_PROGRESS")
    if s["active_handoff_id"]:
        fail(409, "SESSION_BUSY")
    before = await one(
        c, "SELECT next_event FROM users WHERE id=:u FOR UPDATE", u=s["owner_id"]
    )
    from ..storage import env

    counts = await one(
        c,
        """SELECT COUNT(CASE WHEN g.status IN ('queued','running','retry_wait') THEN 1 END) AS active,
        COUNT(CASE WHEN m.created_at>=UTC_TIMESTAMP()-INTERVAL 1 MINUTE THEN 1 END) AS recent
        FROM sessions se JOIN generations g ON g.session_id=se.id JOIN messages m ON m.id=g.assistant_message_id
        WHERE se.owner_id=:u""",
        u=s["owner_id"],
    )
    if counts["active"] >= int(env.get("MAX_ACTIVE_GENERATIONS_PER_USER", 3)) or counts[
        "recent"
    ] >= int(env.get("GENERATION_RATE_LIMIT_PER_MINUTE", 20)):
        raise HTTPException(429, "RATE_LIMITED", headers={"Retry-After": "60"})
    mid = original_message_id or await message(c, s, "user", question)
    aid = await message(c, s, "assistant", "", "pending_review")
    gid, job = uid(), uid()
    await execute(
        c,
        "INSERT INTO generations VALUES(:g,:s,:r,:m,:a,:subjects,'queued',NULL,NULL,:cursor,TIMESTAMPADD(SECOND,:budget,UTC_TIMESTAMP(6)),TIMESTAMPADD(SECOND,:wait,UTC_TIMESTAMP(6)))",
        g=gid,
        s=s["id"],
        r=s["revision"],
        m=mid,
        a=aid,
        subjects=json.dumps(subjects),
        cursor=before["next_event"],
        budget=int(env.get("TASK_TOTAL_BUDGET_SECONDS", 120)),
        wait=int(env.get("QUEUE_WAIT_TIMEOUT_SECONDS", 30)),
    )
    await execute(
        c,
        "INSERT INTO task_jobs(id,generation_id,state) VALUES(:id,:g,'ready')",
        id=job,
        g=gid,
    )
    await execute(c, "INSERT INTO outbox_events(job_id,version) VALUES(:id,1)", id=job)
    await execute(
        c, "UPDATE sessions SET active_generation_id=:g WHERE id=:s", g=gid, s=s["id"]
    )
    mode = env.get("MODEL_PROVIDER", "mock")
    await execute(c, "INSERT INTO answer_modes VALUES(:a,:mode)", a=aid, mode=mode)
    result = {
        "generation_id": gid,
        "session_id": s["id"],
        "revision": s["revision"],
        "user_message_id": mid,
        "assistant_message_id": aid,
        "status": "queued",
        "events_after": str(before["next_event"]),
        "mode": mode,
    }
    await event(c, s["owner_id"], "generation.queued", result)
    return result
