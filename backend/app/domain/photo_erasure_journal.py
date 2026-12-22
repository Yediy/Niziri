"""Independent, pseudonymous erasure journal. No customer IDs or images leave PG.

The journal is a dedicated PostgreSQL database outside the application backup/
restore scope. The API writes the accepted, authenticated intent BEFORE the
application transaction commits. A lost commit is recovered conservatively.
"""
from dataclasses import dataclass
from hashlib import sha256
from hmac import digest, compare_digest
import re
from urllib.parse import urlsplit
from uuid import UUID

import asyncpg


class JournalUnavailable(RuntimeError):
    """Generic public failure; do not leak DSNs or journal content."""


@dataclass(frozen=True)
class JournalEntry:
    tag: str
    receipt_hash: str
    completed: bool


def validate_journal_settings(config) -> bool:
    """All-or-nothing opt-in, independent DB host/database, nonplaceholder key."""
    dsn = config.photo_erasure_journal_url
    key = config.photo_erasure_journal_key
    identity = config.photo_erasure_journal_identity
    if not any((dsn, key, identity)):
        return False
    if not all((dsn, key, identity)):
        raise ValueError("Photo erasure journal requires URL, HMAC key and identity")
    journal, primary = urlsplit(dsn.get_secret_value()), urlsplit(config.database_url)
    key_str = key.get_secret_value()
    if (journal.scheme not in ("postgres", "postgresql") or not journal.hostname
            or not journal.username or journal.path in ("", "/")
            or (journal.hostname, journal.port or 5432) == (primary.hostname, primary.port or 5432)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", key_str)
            or len(set(key_str.lower())) < 12):
        raise ValueError("Use an independent PostgreSQL server and random 32-byte journal HMAC key")
    UUID(str(identity))
    return True


class ErasureJournal:
    def __init__(self, config):
        if not validate_journal_settings(config):
            raise JournalUnavailable("Erasure journal unavailable")
        self.dsn = config.photo_erasure_journal_url.get_secret_value()
        self.key = bytes.fromhex(config.photo_erasure_journal_key.get_secret_value())
        self.identity = UUID(str(config.photo_erasure_journal_identity))

    def tag(self, user_id: UUID) -> str:
        return digest(self.key, str(user_id).encode("ascii"), sha256).hex()

    async def _connect(self):
        try:
            conn = await asyncpg.connect(self.dsn, timeout=5, command_timeout=10)
        except Exception:
            raise JournalUnavailable("Erasure journal unavailable") from None
        try:
            check = await conn.fetchval("SELECT key_check FROM erasure_journal.control WHERE identity=$1",self.identity)
            # A correct DB with a lost/rotated key must never make restored
            # account UUIDs appear unrelated to all retained tombstones.
            if not check or not compare_digest(check,sha256(self.key).hexdigest()):
                raise JournalUnavailable("Erasure journal identity or key mismatch")
            return conn
        except Exception:
            await conn.close(timeout=5)
            raise JournalUnavailable("Erasure journal unavailable") from None

    async def require_locked(self):
        conn = await self._connect()
        try:
            locked = await conn.fetchval("SELECT locked FROM erasure_journal.control WHERE identity=$1", self.identity)
            if locked is not True:
                raise JournalUnavailable("Offline replay requires the independent maintenance lock")
        finally:
            await conn.close(timeout=5)

    async def entries(self, *, allow_locked=False) -> list[JournalEntry]:
        conn = await self._connect()
        try:
            async with conn.transaction(isolation="repeatable_read", readonly=True):
                locked = await conn.fetchval("SELECT locked FROM erasure_journal.control WHERE identity=$1", self.identity)
                if locked is None or (locked and not allow_locked):
                    raise JournalUnavailable("Erasure journal is missing or restoration is locked")
                rows = await conn.fetch("SELECT tag, receipt_hash, completed_at IS NOT NULL AS completed FROM erasure_journal.entries")
                return [JournalEntry(**dict(row)) for row in rows]
        except JournalUnavailable:
            raise
        except Exception:
            raise JournalUnavailable("Erasure journal unavailable") from None
        finally:
            await conn.close(timeout=5)

    async def record(self, user_id: UUID, receipt_hash: str) -> None:
        conn = await self._connect()
        try:
            ok = await conn.fetchval("SELECT erasure_journal.record_intent($1,$2,$3)", self.identity, self.tag(user_id), receipt_hash)
            if not ok:
                raise JournalUnavailable("Erasure journal refused intent")
        except Exception:
            raise JournalUnavailable("Erasure journal could not confirm intent") from None
        finally:
            await conn.close(timeout=5)

    async def mark_complete(self, user_id: UUID) -> None:
        conn = await self._connect()
        try:
            ok = await conn.fetchval("SELECT erasure_journal.mark_completed($1,$2)", self.identity, self.tag(user_id))
            if not ok:
                raise JournalUnavailable("Erasure journal refused completion")
        except JournalUnavailable:
            raise
        except Exception:
            raise JournalUnavailable("Erasure journal unavailable") from None
        finally:
            await conn.close(timeout=5)

    async def contains(self, user_id: UUID, *, allow_locked=False) -> bool:
        return any(x.tag == self.tag(user_id) for x in await self.entries(allow_locked=allow_locked))

    async def assert_available(self, pool, *, strict=False, allow_locked=False) -> None:
        entries = await self.entries(allow_locked=allow_locked)
        if not entries:
            return
        try:
            count = await pool.fetchval(
                "SELECT public.photo_restore_unsafe_count($1,$2,$3,$4)",
                self.key.hex(), [e.tag for e in entries], [e.receipt_hash for e in entries], strict,
            )
        except Exception:
            raise JournalUnavailable("Restore safeguard unavailable") from None
        if count != 0:
            raise JournalUnavailable("Restore erasure replay required")


def get_journal(config) -> ErasureJournal:
    try:
        return ErasureJournal(config)
    except Exception:
        raise JournalUnavailable("Erasure journal unavailable") from None
