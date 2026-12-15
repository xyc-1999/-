from typing import Annotated

from fastapi import APIRouter, Depends

from ..auth.session import identity, role
from ..protocol import TeacherReply
from ..services.domain import event, fail, message, once, session
from ..storage import engine, execute, one, rows
from .sessions import Key

router = APIRouter()
SOURCE = """ FROM handoffs h JOIN sessions s ON s.id=h.session_id AND s.revision=h.revision
 WHERE s.state!='deleted' AND ((:r='student' AND s.owner_id=:u) OR
 (:r='teacher' AND (h.teacher_id=:u OR (h.teacher_id IS NULL AND EXISTS
 (SELECT 1 FROM teacher_subjects ts WHERE ts.teacher_id=:u AND JSON_CONTAINS(h.subjects,JSON_QUOTE(ts.subject_id)))))))"""


async def lookup(c, id, a):
    h = await one(
        c, "SELECT h.*" + SOURCE + " AND h.id=:id", u=a["id"], r=a["role"], id=id
    )
    if not h:
        fail(404, "HANDOFF_NOT_FOUND")
    return h


@router.get("/handoffs")
async def listing(
    *,
    cursor: str | None = None,
    status: str | None = None,
    a: Annotated[dict, Depends(identity)],
):
    role(a, "student", "teacher")
    async with engine.connect() as c:
        items = await rows(
            c,
            "SELECT h.*"
            + SOURCE
            + " AND (:status IS NULL OR h.status=:status) AND (:cur IS NULL OR h.id>:cur) ORDER BY h.id LIMIT 51",
            u=a["id"],
            r=a["role"],
            cur=cursor,
            status=status,
        )
        return {
            "items": items[:50],
            "next_cursor": items[49]["id"] if len(items) > 50 else None,
        }


@router.get("/handoffs/{id}")
async def detail(*, id: str, a: Annotated[dict, Depends(identity)]):
    async with engine.begin() as c:
        h = await lookup(c, id, a)
        await session(c, h["session_id"])
        h = await lookup(c, id, a)
        history = await rows(
            c,
            "SELECT role,content,seq FROM messages WHERE session_id=:s AND revision=:r AND status='completed' ORDER BY seq",
            s=h["session_id"],
            r=h["revision"],
        )
        context = await one(
            c,
            "SELECT trigger_message_id,source,attempts,summary FROM handoff_context WHERE handoff_id=:h",
            h=id,
        )
        return {**h, "messages": history, "context": dict(context) if context else None}


async def change(c, id, a, action, body=None):
    h = await lookup(c, id, a)
    s = await session(c, h["session_id"])
    h = await lookup(c, id, a)
    if s["active_handoff_id"] != id:
        fail(409, "HANDOFF_CLOSED")
    teacher = h["teacher_id"]
    if action == "cancel":
        role(a, "student")
        state = "cancelled"
    else:
        role(a, "teacher")
        if action == "claim":
            if h["status"] != "pending":
                fail(409, "ALREADY_CLAIMED")
            teacher = a["id"]
            state = "assigned"
        else:
            if teacher != a["id"]:
                fail(403, "FORBIDDEN")
            if action == "release" and h["status"] == "assigned":
                teacher = None
                state = "pending"
            elif action == "resolve" and h["status"] == "in_progress":
                state = "resolved"
            elif action == "reply" and h["status"] in {"assigned", "in_progress"}:
                if body.expected_revision != s["revision"]:
                    fail(409, "REVISION_CONFLICT")
                if not body.content.strip() or len(body.content) > 8000:
                    fail(422, "INVALID_MESSAGE")
                state = "in_progress"
            else:
                fail(409, "INVALID_TRANSITION")
    await execute(c, "DELETE FROM handoff_claims WHERE handoff_id=:h", h=id)
    if action == "claim":
        from ..storage import env

        await execute(
            c,
            "INSERT INTO handoff_claims VALUES(:h,TIMESTAMPADD(SECOND,:ttl,UTC_TIMESTAMP()))",
            h=id,
            ttl=int(env.get("TEACHER_CLAIM_TIMEOUT_SECONDS", 300)),
        )
    await execute(
        c,
        "INSERT INTO audit_log(actor,action,object_id) VALUES(:u,:a,:h)",
        u=a["id"],
        a="handoff." + action,
        h=id,
    )
    closed = state in {"resolved", "cancelled"}
    await execute(
        c,
        "UPDATE handoffs SET status=:st,teacher_id=:t,replied=(replied OR :reply) WHERE id=:h",
        h=id,
        t=teacher,
        st=state,
        reply=action == "reply",
    )
    await execute(
        c,
        "UPDATE sessions SET state=:st,active_handoff_id=:h WHERE id=:s",
        st="active"
        if closed
        else "human_pending"
        if state == "pending"
        else "human_active",
        h=None if closed else id,
        s=s["id"],
    )
    result = {
        "session_id": s["id"],
        "revision": s["revision"],
        "handoff_id": id,
        "handoff_status": state,
    }
    if action == "reply":
        mid = await message(c, s, "teacher", body.content)
        stamp = await one(c, "SELECT created_at FROM messages WHERE id=:id", id=mid)
        result.update(
            message_id=mid, role="teacher", created_at=stamp["created_at"].isoformat()
        )
        await event(c, s["owner_id"], "teacher.message.created", result)
    await event(c, s["owner_id"], "handoff.updated", result)
    return result


async def transition(id, a, action):
    async with engine.begin() as c:
        return await change(c, id, a, action)


@router.post("/handoffs/{id}/claim")
async def claim(*, id: str, a: Annotated[dict, Depends(identity)]):
    return await transition(id, a, "claim")


@router.post("/handoffs/{id}/release")
async def release(*, id: str, a: Annotated[dict, Depends(identity)]):
    return await transition(id, a, "release")


@router.post("/handoffs/{id}/cancel")
async def cancel(*, id: str, a: Annotated[dict, Depends(identity)]):
    return await transition(id, a, "cancel")


@router.post("/handoffs/{id}/resolve")
async def resolve(*, id: str, a: Annotated[dict, Depends(identity)]):
    return await transition(id, a, "resolve")


@router.post("/handoffs/{id}/replies", status_code=201)
async def reply(
    *,
    id: str,
    body: TeacherReply,
    idempotency_key: Key,
    a: Annotated[dict, Depends(identity)],
):
    role(a, "teacher")
    async with engine.begin() as c:
        await lookup(c, id, a)
        return await once(
            c,
            a["id"],
            "reply:" + id,
            idempotency_key,
            body.model_dump(),
            lambda: change(c, id, a, "reply", body),
        )
