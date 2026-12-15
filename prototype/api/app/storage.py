"""Shared MySQL and Redis connections. No external calls at import time."""

import os
import secrets
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from redis.asyncio import Redis
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import create_async_engine

load_dotenv(
    next(
        (
            p / ".env"
            for p in Path(__file__).resolve().parents
            if (p / ".env").is_file()
        ),
        Path.cwd() / ".env",
    )
)
env = os.environ
db_url = env.get("DATABASE_URL") or URL.create(
    "mysql+aiomysql",
    username=env.get("MYSQL_USER"),
    password=env.get("MYSQL_PASSWORD"),
    host=env.get("MYSQL_HOST", "localhost"),
    port=int(env.get("MYSQL_PORT", 3306)),
    database=env.get("MYSQL_DB", "qa_prototype"),
    query={"charset": "utf8mb4"},
)
engine = create_async_engine(
    db_url, pool_pre_ping=True, isolation_level="READ COMMITTED"
)
redis_url = env.get("REDIS_URL") or "redis://:" + quote(
    env.get("REDIS_PASSWORD", ""), safe=""
) + "@" + env.get("REDIS_HOST", "localhost") + ":" + env.get(
    "REDIS_PORT", "6379"
) + "/" + env.get("REDIS_DB", "0")
redis = Redis.from_url(
    redis_url, decode_responses=True, socket_connect_timeout=3, socket_timeout=8
)
stream = env.get("REDIS_KEY_PREFIX", "qa:demo:v1") + ":stream:ai"


def uid():
    return secrets.token_hex(16)


async def execute(conn, sql, **params):
    return await conn.execute(text(sql), params)


async def one(conn, sql, **params):
    row = (await execute(conn, sql, **params)).mappings().first()
    return decode(row) if row else None


def decode(row):
    import json

    result = dict(row)
    for key in ("subjects", "citations", "summary"):
        if isinstance(result.get(key), str):
            result[key] = json.loads(result[key])
    return result


async def rows(conn, sql, **params):
    return [decode(r) for r in (await execute(conn, sql, **params)).mappings()]


async def initialize():
    async with engine.begin() as conn:
        for statement in (
            Path(__file__).with_name("schema.sql").read_text(encoding="utf8").split(";")
        ):
            if statement.strip():
                await execute(conn, statement)
        from .auth.password import migrate
        await migrate(conn)
