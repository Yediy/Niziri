"""Isolated private-stage intake only; does not erase photos or final records."""
import asyncio
from hashlib import sha256
import re
import secrets
from uuid import UUID

import asyncpg

from app.security.passwords import verify_password


class ErasureReauthenticationFailed(Exception):
    pass


def receipt_hash(receipt: str) -> str:
    return sha256(receipt.encode("ascii")).hexdigest()


async def accept_erasure_intent(pool: asyncpg.Pool, user_id: UUID, password: str, receipt: str | None = None, *, fixture_email: str | None = None) -> str:
    if not 1 <= len(password.encode("utf-8")) <= 72:
        raise ErasureReauthenticationFailed()

    receipt = receipt or secrets.token_urlsafe(32)
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_user_id', $1, true)", str(user_id))
            user = await conn.fetchrow(
                "SELECT password_hash, email FROM users WHERE id = $1 AND is_active AND deleted_at IS NULL FOR UPDATE",
                user_id,
            )
            if user is None or (fixture_email is not None and user["email"] != fixture_email):
                raise ErasureReauthenticationFailed()
            if not await asyncio.to_thread(verify_password, password, user["password_hash"]):
                raise ErasureReauthenticationFailed()
            await conn.execute(
                "INSERT INTO photo_account_erasure (receipt_hash, user_id) VALUES ($1, $2)",
                receipt_hash(receipt), user_id,
            )
            await conn.execute(
                "UPDATE users SET is_active = false, deleted_at = now() WHERE id = $1", user_id,
            )
            await conn.execute(
                "UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", user_id,
            )
    return receipt


async def get_erasure_status(pool: asyncpg.Pool, receipt: str) -> str | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", receipt):
        return None
    return await pool.fetchval("SELECT public.lookup_photo_erasure_status($1)", receipt_hash(receipt))
