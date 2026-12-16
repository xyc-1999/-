import asyncio
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field

from ..auth.session import identity, role
from ..protocol import Question
from ..services.domain import (
    cancel,
    enqueue,
    event,
    fail,
    message,
    once,
    parsed,
    scope,
    session,
    transfer,
)
from ..storage import engine, env, execute, one, rows, uid

router = APIRouter()
Key = Annotated[str, Header(alias="Idempotency-Key")]


async def student(*, actor: Annotated[dict, Depends(identity)]):
    role(actor, "student")
    return actor["id"]


class Settings(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    subject_ids: list[str] | None = Field(None, max_length=3)


class Speech(BaseModel):
    content: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    expected_revision: int = Field(ge=1)


@router.post("/sessions", status_code=201)
async def create(
    *, body: Settings | None = None, user: Annotated[str, Depends(student)]
):
    async with engine.begin() as c:
        body = body or Settings()
        sid = uid()
        await scope(c, body.subject_ids or [])
        await execute(
            c,
            "INSERT INTO sessions(id,owner_id,title,subjects) VALUES(:s,:u,:t,:p)",
            s=sid,
            u=user,
            t=body.title or "新会话",
            p=json.dumps(body.subject_ids or []),
        )
        return dict(await session(c, sid, user))


@router.get("/sessions")
async def listing(
    *,
    cursor: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    user: Annotated[str, Depends(student)],
):
    async with engine.connect() as c:
        args = {"u": user, "n": limit + 1}
        where = ""
        if cursor:
            anchor = await one(
                c,
                "SELECT updated_at,id FROM sessions WHERE id=:s AND owner_id=:u",
                s=cursor,
                u=user,
            )
            if not anchor:
                fail(422, "INVALID_CURSOR")
            where = " AND (updated_at,id)<(:t,:s)"
            args.update(t=anchor["updated_at"], s=cursor)
        items = await rows(
            c,
            "SELECT * FROM sessions WHERE owner_id=:u AND state!='deleted'"
            + where
            + " ORDER BY updated_at DESC,id DESC LIMIT :n",
            **args,
        )
        return {
            "items": items[:limit],
            "next_cursor": items[limit - 1]["id"] if len(items) > limit else None,
        }


@router.patch("/sessions/{id}")
async def edit(*, id: str, body: Settings, user: Annotated[str, Depends(student)]):
    async with engine.begin() as c:
        await session(c, id, user)
        if body.subject_ids is not None:
            await scope(c, body.subject_ids)
        await execute(
            c,
            "UPDATE sessions SET title=COALESCE(:t,title),subjects=COALESCE(:p,subjects) WHERE id=:s",
            t=body.title,
            p=json.dumps(body.subject_ids) if body.subject_ids is not None else None,
            s=id,
        )
        return dict(await session(c, id, user))


async def reset(id, user, state):
    async with engine.begin() as c:
        s = await session(c, id, user)
        await cancel(c, s)
        await execute(
            c,
            "INSERT INTO audit_log(actor,action,object_id) VALUES(:u,:a,:s)",
            u=user,
            a="session.delete" if state == "deleted" else "session.clear",
            s=id,
        )
        await execute(
            c,
            "UPDATE handoffs SET status='cancelled' WHERE id=:h",
            h=s["active_handoff_id"],
        )
        await execute(
            c,
            "UPDATE sessions SET revision=revision+1,state=:st,active_handoff_id=NULL,clarifications=0 WHERE id=:s",
            st=state,
            s=id,
        )
        result = {"session_id": id, "revision": s["revision"] + 1}
        await event(c, user, "session.cleared", result)
        return result


@router.post("/sessions/{id}/clear")
async def clear(*, id: str, user: Annotated[str, Depends(student)]):
    return await reset(id, user, "active")


@router.delete("/sessions/{id}", status_code=204)
async def remove(*, id: str, user: Annotated[str, Depends(student)]):
    await reset(id, user, "deleted")
    return Response(status_code=204)


@router.get("/sessions/{id}/messages")
async def history(
    *,
    id: str,
    cursor: int | None = None,
    limit: int = Query(30, ge=1, le=100),
    order: Literal["asc", "desc"] = "desc",
    user: Annotated[str, Depends(student)],
):
    async with engine.begin() as c:
        s = await session(c, id, user)
        op = ">" if order == "asc" else "<"
        items = await rows(
            c,
            f"SELECT m.*,CASE WHEN m.status IN ('failed','cancelled') THEN (SELECT x.id FROM generations x WHERE x.session_id=:s AND x.assistant_message_id=m.id LIMIT 1) END AS generation_id,ak.kind AS answer_kind,COALESCE(am.mode,'mock') AS mode FROM messages m LEFT JOIN answer_kinds ak ON ak.message_id=m.id LEFT JOIN answer_modes am ON am.message_id=m.id WHERE session_id=:s AND revision=:r AND (:cur IS NULL OR seq {op} :cur) ORDER BY seq {order} LIMIT :n",
            s=id,
            r=s["revision"],
            cur=cursor,
            n=limit + 1,
        )
        return {
            "items": items[:limit],
            "next_cursor": items[limit - 1]["seq"] if len(items) > limit else None,
        }


@router.post("/sessions/{id}/messages", status_code=201)
async def speak(*, id: str, body: Speech, user: Annotated[str, Depends(student)]):
    async with engine.begin() as c:
        s = await session(c, id, user)
        if not s["active_handoff_id"] or body.expected_revision != s["revision"]:
            fail(409, "SESSION_STATE_CHANGED")
        mid = await message(c, s, "user", body.content)
        return {"message_id": mid, "session_id": id, "revision": s["revision"]}


@router.post("/sessions/{id}/handoffs")
async def request_teacher(
    *, id: str, idempotency_key: Key, user: Annotated[str, Depends(student)]
):
    async with engine.begin() as c:
        s = await session(c, id, user)

        async def run():
            await cancel(c, s)
            return dict(
                await transfer(
                    c, s, await scope(c, parsed(s["subjects"])), "student_requested"
                )
            )

        return await once(
            c, user, "handoff:" + id, idempotency_key, {"revision": s["revision"]}, run
        )


@router.post("/sessions/{id}/generations", status_code=202)
async def ask(
    *,
    id: str,
    body: Question,
    idempotency_key: Key,
    response: Response,
    user: Annotated[str, Depends(student)],
):
    from .generations import snapshot

    if body.response_mode not in {"stream", "normal"}:
        fail(422, "INVALID_RESPONSE_MODE")
    async with engine.begin() as c:
        s = await session(c, id, user)

        async def run():
            if body.expected_revision != s["revision"]:
                fail(409, "REVISION_CONFLICT")
            return await enqueue(
                c,
                s,
                body.message,
                await scope(c, body.subject_ids or parsed(s["subjects"])),
            )

        if body.expected_revision != s["revision"]:
            fail(409, "REVISION_CONFLICT")
        result = await once(
            c, user, "ask:" + id, idempotency_key, body.model_dump(), run
        )
    if body.response_mode != "stream":
        for _ in range(4 * int(env.get("SYNC_WAIT_SECONDS", 10))):
            async with engine.connect() as c:
                current = await snapshot(c, result["generation_id"], user)
            if current["status"] not in {"queued", "running", "retry_wait"}:
                response.status_code = 200
                return current
            await asyncio.sleep(0.25)
    return result
