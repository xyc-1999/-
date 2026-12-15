"""Password hashing and one-time upgrade of existing accounts."""
import asyncio
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type
from sqlalchemy import text

hasher = PasswordHasher(type=Type.ID)
dummy = hasher.hash(secrets.token_urlsafe(32))
slots = asyncio.Semaphore(3)


async def hash_password(value):
    async with slots:
        return await asyncio.to_thread(hasher.hash, value)


async def verify(encoded, value):
    async with slots:
        try:
            return await asyncio.to_thread(hasher.verify, encoded or dummy, value) and bool(encoded)
        except (InvalidHashError, VerificationError):
            return False


async def migrate(conn):
    columns = set((await conn.execute(text("""SELECT COLUMN_NAME FROM information_schema.columns
        WHERE table_schema=DATABASE() AND table_name='users'"""))).scalars())
    definitions = {
        "username": "varchar(64) COLLATE utf8mb4_bin UNIQUE",
        "password_hash": "varchar(255)",
        "status": "enum('active','disabled') NOT NULL DEFAULT 'active'",
        "must_change_password": "boolean NOT NULL DEFAULT TRUE",
        "last_login_at": "datetime(6)",
        "created_at": "datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)",
        "updated_at": "datetime(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)",
    }
    missing = [f"ADD COLUMN {key} {spec}" for key, spec in definitions.items() if key not in columns]
    if missing:
        await conn.execute(text("ALTER TABLE users " + ", ".join(missing)))
    await conn.execute(text("UPDATE users SET username=id WHERE username IS NULL"))
    await conn.execute(text("""CREATE TABLE IF NOT EXISTS account_sessions LIKE identities"""))
