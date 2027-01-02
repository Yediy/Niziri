"""A separate bounded connection fences private photo work and final erasure."""
import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg

# Dedicated direct connections never exhaust the app pool while a holder
# enters normal RLS transactions. Across replicas the lock lives in Postgres.
_slots = asyncio.Semaphore(4)


class PhotoOperationBusy(Exception):
    pass


@asynccontextmanager
async def private_photo_operation(dsn: str, user_id: UUID):
    async with _slots:
        conn = await asyncpg.connect(dsn, timeout=5, command_timeout=5)
        try:
            acquired = await conn.fetchval(
                "SELECT pg_try_advisory_lock(hashtextextended($1, 552177))", str(user_id)
            )
            if not acquired:
                raise PhotoOperationBusy()
            yield
        finally:
            await conn.close(timeout=5)
