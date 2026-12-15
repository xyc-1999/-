from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..services.domain import fail
from ..storage import engine, execute, one
from .sessions import student

router = APIRouter()


class Feedback(BaseModel):
    rating: Literal["up", "down"]
    reason: str = Field("", max_length=2000)


@router.put("/messages/{id}/feedback")
async def feedback(*, id: str, body: Feedback, user: Annotated[str, Depends(student)]):
    async with engine.begin() as c:
        found = await one(
            c,
            "SELECT m.id FROM messages m JOIN sessions s ON s.id=m.session_id AND s.revision=m.revision WHERE m.id=:m AND s.owner_id=:u AND s.state!='deleted' AND m.status='completed' AND m.role IN ('assistant','teacher') FOR UPDATE",
            m=id,
            u=user,
        )
        if not found:
            fail(404, "MESSAGE_NOT_FOUND")
        await execute(
            c,
            "INSERT INTO feedback VALUES(:m,:u,:r,:t) ON DUPLICATE KEY UPDATE rating=:r,reason=:t",
            m=id,
            u=user,
            r=body.rating,
            t=body.reason,
        )
        return dict(message_id=id, **body.model_dump())
