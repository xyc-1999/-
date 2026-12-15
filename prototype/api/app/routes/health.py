import asyncio

from fastapi import APIRouter
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from ..services.domain import fail
from ..storage import engine, execute, redis, env

router = APIRouter()


@router.get("/health/live")
async def live():
    return {"status": "live"}


@router.get("/health/ready")
async def ready():
    try:
        async with asyncio.timeout(4):
            async with engine.connect() as c:
                await execute(c, "SELECT 1 FROM subjects LIMIT 1")
            await redis.ping()
            if env.get("RETRIEVAL_PROVIDER") == "milvus":
                from ..providers.vectors import ready as check_index
                try:
                    await asyncio.to_thread(check_index)
                except Exception:
                    fail(503,"MILVUS_UNAVAILABLE")
    except (SQLAlchemyError, RedisError, TimeoutError, OSError):
        fail(503, "DEPENDENCY_UNAVAILABLE")
    return {"status": "ready"}
