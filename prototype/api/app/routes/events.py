import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, HTTPException
from fastapi.responses import StreamingResponse

from ..auth.session import identity
from ..services.domain import fail, parsed
from ..storage import engine, env, one, rows

router = APIRouter()


@router.get("/events")
async def subscribe(
    *,
    request: Request,
    after: int = 0,
    last_event_id: int | None = Header(None, alias="Last-Event-ID"),
    actor: Annotated[dict, Depends(identity)],
):
    cursor = after if last_event_id is None else last_event_id
    async with engine.connect() as c:
        bounds = await one(
            c,
            "SELECT next_event,(SELECT MIN(seq) FROM events WHERE user_id=:u) AS oldest FROM users WHERE id=:u",
            u=actor["id"],
        )
        if cursor < 0 or cursor > bounds["next_event"]:
            fail(422, "INVALID_CURSOR")
        if cursor < (bounds["oldest"] or bounds["next_event"] + 1) - 1:
            fail(410, "EVENT_CURSOR_EXPIRED")

    async def frames():
        seq = cursor
        heartbeat = asyncio.get_running_loop().time()
        while not await request.is_disconnected():
            try:
                current = await identity(request)
            except HTTPException:
                return
            if current["role"] != actor["role"]:
                return
            async with engine.connect() as c:
                batch = await rows(
                    c,
                    "SELECT seq,type,payload FROM events WHERE user_id=:u AND seq>:n ORDER BY seq LIMIT 100",
                    u=actor["id"],
                    n=seq,
                )
            for row in batch:
                seq = row["seq"]
                yield f"id: {seq}\nevent: {row['type']}\ndata: {json.dumps(parsed(row['payload']), ensure_ascii=False)}\n\n"
            if asyncio.get_running_loop().time() - heartbeat >= int(
                env.get("SSE_HEARTBEAT_SECONDS", 15)
            ):
                yield ": heartbeat\n\n"
                heartbeat = asyncio.get_running_loop().time()
            if len(batch) < 100:
                await asyncio.sleep(0.4)

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
