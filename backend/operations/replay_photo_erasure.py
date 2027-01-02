"""Offline restoration only. Run with the app and all workers stopped.

Usage: python -m operations.replay_photo_erasure {fence,sweep,verify}
Requires independent journal locked by owner. Does not unlock any database.
"""
import argparse
import asyncio

import asyncpg

from app.domain.photo_erasure_journal import get_journal, JournalUnavailable
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore
from app.storage.r2 import CloudflareR2ObjectStorage
from app.workers.image_cleanup import finalize_ready_photo_erasures, run_cleanup_sweep
from app.workers.image_worker_settings import ImageWorkerSettings


async def _main(mode):
    settings = ImageWorkerSettings()
    if not settings.photo_erasure_database_url:
        raise JournalUnavailable("Dedicated eraser credential required")
    journal = get_journal(settings)
    await journal.require_locked()
    conn = await asyncpg.connect(settings.photo_erasure_database_url, timeout=5, command_timeout=30)
    try:
        entries = await journal.entries(allow_locked=True)
        if mode == "fence":
            count = 0
            for entry in entries:
                count += bool(await conn.fetchval("SELECT public.replay_photo_erasure($1,$2,$3)",
                                                 journal.key.hex(), entry.tag, entry.receipt_hash))
            await journal.assert_available(conn, allow_locked=True)
            print(f"Restore fence complete: {count} matching accounts; no client traffic authorized.")
        elif mode == "verify":
            await journal.assert_available(conn, strict=True, allow_locked=True)
            print("All matched accounts and live relational data absent; journal remains locked.")
        else:
            await journal.assert_available(conn, allow_locked=True)
            pool = await settings.open_pool("niziri-offline-restore-sweep")
            try:
                store = EphemeralAnalysisImageStore(CloudflareR2ObjectStorage(
                    account_id=settings.r2_account_id, access_key_id=settings.r2_access_key_id,
                    secret_access_key=settings.r2_secret_access_key, bucket=settings.r2_bucket,
                    endpoint_url=settings.r2_endpoint,
                ))
                sweep = await run_cleanup_sweep(pool, store, private_photo_dsn=settings.database_url)
                count = await finalize_ready_photo_erasures(settings.photo_erasure_database_url,
                                                           journal=journal, replay=True)
                print(f"Cleanup deleted={sweep.deleted} failures={sweep.failed} finalized={count}; lock remains.")
            finally:
                await pool.close()
    finally:
        await conn.close(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fence", "sweep", "verify"))
    asyncio.run(_main(parser.parse_args().mode))
