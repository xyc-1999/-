import secrets

from fastapi import Request

from ..services.domain import digest, fail
from ..storage import engine, env, one

COOKIE = env.get("SESSION_COOKIE_NAME", "qa_session")


async def authenticated(request: Request):
    token = request.cookies.get(COOKIE, "")
    async with engine.connect() as c:
        actor = await one(
            c,
            "SELECT u.id,u.username,u.must_change_password,u.role,u.display_name,i.csrf FROM account_sessions i JOIN users u ON i.user_id=u.id WHERE u.status='active' AND u.password_hash IS NOT NULL AND u.role IN ('student','teacher','admin') AND token=:t AND expires_at>UTC_TIMESTAMP()",
            t=digest(token),
        )
    if not actor:
        fail(401, "UNAUTHENTICATED")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and not secrets.compare_digest(
        actor["csrf"], request.headers.get("X-CSRF-Token", "")
    ):
        fail(403, "CSRF_INVALID")
    return actor


async def identity(request: Request):
    actor = await authenticated(request)
    if actor["must_change_password"]:
        fail(403, "PASSWORD_CHANGE_REQUIRED")
    return actor


def role(actor, *roles):
    if actor["role"] not in roles:
        fail(403, "FORBIDDEN")
