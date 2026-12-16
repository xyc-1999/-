"""管理工作台的答疑执行记录。"""
import json
from fastapi import APIRouter, Depends, Query

from .admin import administrator
from ..storage import engine, rows

router = APIRouter(prefix="/admin/agent-logs", dependencies=[Depends(administrator)])


@router.get("")
async def recent(generation_id: str = Query("", max_length=32),
                 session_id: str = Query("", max_length=32),
                 before: int | None = Query(None, gt=0)):
    async with engine.connect() as c:
        items = await rows(c, """SELECT l.generation_id,MAX(l.id) cursor_id,
            MAX(l.created_at) created_at,g.status,g.reason_code, l.session_id
            FROM agent_execution_logs l JOIN generations g ON g.id=l.generation_id
            WHERE (:g='' OR l.generation_id=:g) AND (:s='' OR l.session_id=:s)
            GROUP BY l.generation_id,l.session_id,g.status,g.reason_code
            HAVING (:b IS NULL OR MAX(l.id)<:b)
            ORDER BY cursor_id DESC LIMIT 21""", g=generation_id,s=session_id,b=before)
    return {"items":items[:20],"next":items[19]["cursor_id"] if len(items)>20 else None}


@router.get("/outcomes/summary")
async def outcomes():
    async with engine.connect() as c:
        items = await rows(c, """SELECT status,reason_code,COUNT(*) AS total FROM generations
            WHERE status IN ('handed_off','failed') GROUP BY status,reason_code
            ORDER BY status,total DESC""")
    return {"items": items}


@router.get("/{generation_id}")
async def detail(generation_id: str):
    async with engine.connect() as c:
        items = await rows(c, """SELECT id,node_name,attempt,status,reason_code,duration_ms,details
            FROM agent_execution_logs WHERE generation_id=:g ORDER BY id""",g=generation_id)
    for item in items:
        if isinstance(item["details"], str):
            item["details"] = json.loads(item["details"])
    return {"items":items}
