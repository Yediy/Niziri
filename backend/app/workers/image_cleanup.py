"""Part IV, Phase 22's safety-net cleanup mechanism. The PRIMARY
deletion path is the CV worker itself (app/workers/analysis_worker.py)
deleting its own image immediately after terminal processing. This
module is the safety net for what that primary path can't cover: a
worker crash, a killed process, a network failure, or an R2 timeout
between "processing finished" and "delete call completed" -- an
application-level delete call alone does not protect against any of
those, so a second, independent mechanism (this sweeper, driven by the
DB-tracked image_expires_at rather than the worker's own control flow)
is required, not merely nice to have.

Intended to run periodically (a scheduled job/cron -- how that
scheduling itself is wired up is a deployment concern documented in
WORKER_OPERATIONS.md, not this module's job) via `python -m
app.workers.image_cleanup`.
"""
import asyncio
import logging
from dataclasses import dataclass, field
from typing import List

import asyncpg

from app.db import analysis_repository
from app.observability import events as observability_events
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore

logger = logging.getLogger(__name__)


@dataclass
class CleanupSweepResult:
    attempted: int = 0
    deleted: int = 0
    failed: int = 0
    failed_request_ids: List[str] = field(default_factory=list)


async def run_cleanup_sweep(
    pool: asyncpg.Pool,
    image_store: EphemeralAnalysisImageStore,
    *,
    batch_limit: int = 100,
    private_photo_dsn: str | None = None,
) -> CleanupSweepResult:
    """One sweep: finds overdue images (across every user --
    find_overdue_ephemeral_images() is a SECURITY DEFINER function
    exactly for this cross-user need), attempts to delete each, and
    only clears the DB-side reference once deletion is *confirmed*
    (delete_if_confirmed() returning True) -- so a storage-unavailable
    failure leaves the reference in place for the next sweep to retry,
    rather than silently losing track of an orphaned object.

    Tracks failures explicitly (Phase 22's own requirement) rather than
    only logging and moving on -- the returned CleanupSweepResult is
    what Part VIII's metrics layer (raw-image cleanup failures) reads.
    """
    result = CleanupSweepResult()
    overdue = await analysis_repository.find_overdue_ephemeral_images(pool, batch_limit=batch_limit)

    async def clean(row):
        result.attempted += 1
        confirmed = await image_store.delete_if_confirmed(row["image_object_key"])
        if confirmed:
            await analysis_repository.clear_image_reference(pool, row["id"])
            result.deleted += 1
        else:
            result.failed += 1
            result.failed_request_ids.append(str(row["id"]))
            observability_events.image_cleanup_failure(analysis_request_id=str(row["id"]))
            logger.warning(
                "image_cleanup: failed to confirm deletion for analysis_request_id=%s (object storage unreachable, will retry next sweep)",
                row["id"],
            )

    from app.db.private_photo_gate import PhotoOperationBusy, private_photo_operation

    for row in overdue:
        if private_photo_dsn is None:
            await clean(row)
        else:
            try:
                async with private_photo_operation(private_photo_dsn, row["user_id"]):
                    await clean(row)
            except PhotoOperationBusy:
                # Another operation still owns the account, so neither
                # storage nor its reference may be touched this sweep.
                continue

    return result


async def finalize_ready_photo_erasures(dsn: str, *, journal=None, replay=False) -> int:
    """Only called in isolated staging with a dedicated worker credential."""
    conn = await asyncpg.connect(dsn, timeout=5, command_timeout=15)
    finalized = 0
    try:
        for row in await conn.fetch("SELECT user_id FROM public.ready_photo_erasures()"):
            try:
                if journal is not None and not await journal.contains(row["user_id"], allow_locked=replay):
                    logger.warning("Photo erasure has no independent journal confirmation; retaining intent")
                    continue
                done = await conn.fetchval("SELECT public.finalize_photo_erasure($1)", row["user_id"])
                finalized += bool(done)
                if done and journal is not None:
                    await journal.mark_complete(row["user_id"])
            except (asyncpg.ForeignKeyViolationError, asyncpg.SerializationError):
                logger.warning("photo erasure could not finalize; durable intent retained for retry")
    finally:
        await conn.close(timeout=5)
    return finalized


async def _main() -> None:
    """Real entry point: `python -m app.workers.image_cleanup`. Not
    itself a scheduler -- run this on whatever cadence the deployment's
    job scheduler configures (see WORKER_OPERATIONS.md)."""
    from app.workers.image_worker_settings import ImageWorkerSettings
    from app.storage.r2 import CloudflareR2ObjectStorage

    settings = ImageWorkerSettings()
    pool = await settings.open_pool("niziri-image-cleanup")
    try:
        journal = None
        if settings.photo_erasure_journal_url:
            from app.domain.photo_erasure_journal import get_journal
            journal = get_journal(settings)
            await journal.assert_available(pool)
        if settings.storage_provider == "gcs":
            from app.storage.gcs import GoogleCloudObjectStorage
            object_storage = GoogleCloudObjectStorage(project=settings.gcs_project, bucket=settings.gcs_bucket)
        else:
            object_storage = CloudflareR2ObjectStorage(
                account_id=settings.r2_account_id,
                access_key_id=settings.r2_access_key_id,
                secret_access_key=settings.r2_secret_access_key,
                bucket=settings.r2_bucket,
                endpoint_url=settings.r2_endpoint,
            )
        image_store = EphemeralAnalysisImageStore(object_storage)
        result = await run_cleanup_sweep(
            pool, image_store,
            private_photo_dsn=settings.database_url if settings.private_photo_beta else None,
        )
        logger.info(
            "image_cleanup: sweep complete -- attempted=%d deleted=%d failed=%d",
            result.attempted, result.deleted, result.failed,
        )
        if settings.photo_erasure_database_url:
            final_count = await finalize_ready_photo_erasures(settings.photo_erasure_database_url, journal=journal)
            logger.info("image_cleanup: private photo accounts finalized=%d", final_count)
    finally:
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_main())
