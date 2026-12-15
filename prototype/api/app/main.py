import json
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException

from .providers.llm_model import create_model
from .routes import (
    admin,
    agent_logs,
    events,
    generations,
    handoffs,
    health,
    identity,
    messages,
    sessions,
    subjects,
    users,
)
from .storage import engine, env, initialize, redis


@asynccontextmanager
async def lifespan(app):
    create_model(env)
    await initialize()
    yield
    await redis.aclose()
    await engine.dispose()


app = FastAPI(title="中小学智能问答系统", version="0.4", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=json.loads(env.get("CORS_ALLOWED_ORIGINS", "[]")),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key", "Last-Event-ID"],
)
for module in (
    admin,
    agent_logs,
    events,
    generations,
    handoffs,
    health,
    identity,
    messages,
    sessions,
    subjects,
    users,
):
    app.include_router(module.router, prefix="/api/v1")


def error(status, code, message):
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": uuid4().hex,
                "retryable": status == 503,
            }
        },
    )


@app.exception_handler(RequestValidationError)
async def validation(request: Request, exc):
    return error(422, "VALIDATION_ERROR", "请求参数未通过校验。")


@app.exception_handler(HTTPException)
async def business(request: Request, exc):
    response = error(exc.status_code, exc.detail, exc.detail)
    response.headers.update(exc.headers or {})
    return response


@app.exception_handler(IntegrityError)
async def conflict(request: Request, exc):
    return error(409, "CONFLICT", "记录冲突。")


@app.exception_handler(OperationalError)
async def unavailable(request: Request, exc):
    return error(503, "DATABASE_UNAVAILABLE", "数据库操作暂时未能完成。")
