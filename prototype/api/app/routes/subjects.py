from typing import Annotated

from fastapi import APIRouter, Depends

from ..auth.session import identity
from ..storage import engine, rows

router = APIRouter()


@router.get("/subjects")
async def subjects(*, actor: Annotated[dict, Depends(identity)]):
    async with engine.connect() as c:
        return {
            "items": await rows(
                c,
                "SELECT id,code,name,sort_order FROM subjects WHERE enabled=1 ORDER BY sort_order,id",
            )
        }
