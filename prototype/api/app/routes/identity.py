import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from redis.exceptions import RedisError

from ..auth.password import hash_password, verify
from ..auth.session import COOKIE, authenticated
from ..services.domain import digest, fail
from ..storage import engine, env, execute, one, redis


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=128)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: SecretStr = Field(min_length=10, max_length=128)


router = APIRouter()
Actor = Annotated[dict, Depends(authenticated)]


def profile(actor, csrf):
    return {**{k: actor[k] for k in ("id","username","display_name","role")},
            "must_change_password": bool(actor["must_change_password"]), "csrf_token": csrf}


async def throttle(name):
    key = env.get("REDIS_KEY_PREFIX","qa") + ":login:" + digest(name)
    try:
        count = await redis.eval("""
            local n=redis.call('INCR',KEYS[1])
            if n==1 then redis.call('EXPIRE',KEYS[1],300) end
            return n""",1,key)
    except RedisError:
        fail(503,"DEPENDENCY_UNAVAILABLE")
    if count > 8:
        fail(429,"LOGIN_LIMIT")
    return key


@router.post("/auth/sign-in")
async def sign_in(body: Login, request: Request, response: Response):
    if request.headers.get("sec-fetch-site") == "cross-site" or not request.headers.get(
        "content-type","").lower().startswith("application/json"):
        fail(403,"CROSS_SITE")
    username = body.username.strip()
    key = await throttle(username)
    async with engine.connect() as c:
        row = await one(c, "SELECT id,password_hash FROM users WHERE username=:u", u=username)
    if not await verify(row and row["password_hash"], body.password.get_secret_value()):
        fail(401,"INVALID_LOGIN")
    token, csrf = secrets.token_urlsafe(32), secrets.token_hex(32)
    ttl = int(env.get("SESSION_TTL_SECONDS",604800))
    async with engine.begin() as c:
        actor = await one(c, """SELECT id,username,role,display_name,must_change_password FROM users
            WHERE id=:id AND status='active' AND BINARY password_hash=:h
            AND role IN ('student','teacher','admin') FOR UPDATE""",id=row["id"],h=row["password_hash"])
        if not actor:
            fail(401,"INVALID_LOGIN")
        await redis.delete(key)
        await execute(c,"DELETE FROM account_sessions WHERE token=:t",t=digest(request.cookies.get(COOKIE,"")))
        await execute(c,"UPDATE users SET last_login_at=UTC_TIMESTAMP(6) WHERE id=:u",u=actor["id"])
        await execute(c,"INSERT INTO account_sessions VALUES(:t,:u,:csrf,TIMESTAMPADD(SECOND,:ttl,UTC_TIMESTAMP()))",
                      t=digest(token),u=actor["id"],csrf=csrf,ttl=ttl)
    response.headers["Cache-Control"]="no-store"
    response.set_cookie(COOKIE,token,httponly=True,secure=env.get("SESSION_COOKIE_SECURE","false").lower()=="true",
                        samesite="lax",max_age=ttl)
    return profile(actor,csrf)


@router.get("/me")
async def me(response: Response, actor: Actor):
    response.headers["Cache-Control"]="no-store"
    return profile(actor,actor["csrf"])


@router.post("/auth/change-password")
async def change_password(body: PasswordChange, actor: Actor, response: Response):
    old, new = body.current_password.get_secret_value(), body.new_password.get_secret_value()
    if old == new or len(new.strip()) < 10 or new == actor["username"]:
        fail(422,"INVALID_NEW_PASSWORD")
    key = await throttle("change:"+actor["id"])
    async with engine.connect() as c:
        row = await one(c,"SELECT password_hash FROM users WHERE id=:u",u=actor["id"])
    if not await verify(row["password_hash"],old):
        fail(400,"INVALID_CURRENT_PASSWORD")
    encoded = await hash_password(new)
    async with engine.begin() as c:
        changed = await execute(c,"""UPDATE users SET password_hash=:h,must_change_password=0
            WHERE id=:u AND BINARY password_hash=:old AND status='active'""",
            u=actor["id"],h=encoded,old=row["password_hash"])
        if not changed.rowcount:
            fail(401,"UNAUTHENTICATED")
        await execute(c,"DELETE FROM account_sessions WHERE user_id=:u",u=actor["id"])
        await redis.delete(key)
    response.delete_cookie(COOKIE)
    return {"changed":True}


@router.post("/auth/sign-out")
async def sign_out(request: Request, response: Response, actor: Actor):
    async with engine.begin() as c:
        await execute(c,"DELETE FROM account_sessions WHERE token=:t",t=digest(request.cookies[COOKIE]))
    response.delete_cookie(COOKIE)
    return {"signed_out":True}
