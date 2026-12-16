from typing import Annotated

from fastapi import APIRouter, Depends

from ..services.domain import handoff_notice, cancel, enqueue, fail, once, parsed, scope, session
from ..storage import engine, one
from .sessions import Key, student

router = APIRouter()


async def snapshot(c, gid, user):
    g = await one(
        c,
        """SELECT ak.kind AS answer_kind,COALESCE(am.mode,'mock') AS mode,g.id AS generation_id,g.session_id,g.revision,g.user_message_id,g.assistant_message_id,g.status,g.reason_code,g.handoff_id,h.status AS handoff_status,m.content AS message,g.subjects,q.content AS question,g.events_after
        FROM generations g JOIN sessions s ON g.session_id=s.id AND g.revision=s.revision
        JOIN messages m ON m.id=g.assistant_message_id JOIN messages q ON q.id=g.user_message_id
        LEFT JOIN answer_kinds ak ON ak.message_id=m.id LEFT JOIN answer_modes am ON am.message_id=m.id LEFT JOIN handoffs h ON h.id=g.handoff_id WHERE g.id=:g AND s.owner_id=:u AND s.state!='deleted'""",
        g=gid,
        u=user,
    )
    if not g:
        fail(404, "GENERATION_NOT_FOUND")
    return dict(
        g,
        answer=g["message"] if g["status"] == "completed" else None,
        notice=handoff_notice(g["reason_code"]) if g["handoff_id"] else (g["message"] if g["status"] == "failed" else None),
    )


@router.get("/generations/{id}")
async def get(*, id: str, user: Annotated[str, Depends(student)]):
    async with engine.connect() as c:
        return await snapshot(c, id, user)


@router.post("/generations/{id}/cancel")
async def stop(*, id: str, user: Annotated[str, Depends(student)]):
    async with engine.begin() as c:
        g = await snapshot(c, id, user)
        s = await session(c, g["session_id"], user)
        if s["active_generation_id"] == id:
            await cancel(c, s)
        return await snapshot(c, id, user)


@router.post("/generations/{id}/retry", status_code=202)
async def retry(
    *, id: str, idempotency_key: Key, user: Annotated[str, Depends(student)]
):
    async with engine.begin() as c:
        g = await snapshot(c, id, user)
        s = await session(c, g["session_id"], user)

        async def run():
            if (
                g["status"] not in {"cancelled", "failed"}
                or g["revision"] != s["revision"]
            ):
                fail(409, "RETRY_CONFLICT")
            return await enqueue(
                c,
                s,
                g["question"],
                await scope(c, parsed(g["subjects"])),
                original_message_id=g["user_message_id"],
            )

        return await once(c, user, "retry:" + id, idempotency_key, {}, run)
