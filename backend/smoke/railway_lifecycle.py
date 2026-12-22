"""Bounded private fixture-only smoke; never point at an existing database."""
import asyncio, base64, os, sys, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import asyncpg
from alembic import command
from alembic.config import Config
from app.db import analysis_repository
from app.db.consent_repository import REQUIRED_CONSENT_TYPE, REQUIRED_POLICY_VERSION, record_consent
from app.domain.analysis_submission_service import AnalysisSubmissionService
from app.domain.entitlement import FreeTierEntitlementService, UsagePolicyService
from app.queue.postgres_queue import PostgresJobQueue
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore
from app.storage.r2 import CloudflareR2ObjectStorage
from app.workers.image_worker_settings import ImageWorkerSettings

OWNER = "postgresql://postgres@127.0.0.1:5432/skincare_test"
APP = "postgresql://skincare_app:skincare_app_dev_only@127.0.0.1:5432/skincare_test"

async def main():
    # No inherited DB addresses are used. Shell starts local empty Postgres.
    os.environ["DATABASE_URL"] = APP
    os.environ["ENVIRONMENT"] = "staging"
    settings = ImageWorkerSettings()
    assert settings.r2_endpoint and settings.r2_endpoint.startswith("https://")
    assert settings.r2_bucket.startswith("niziri-worker-smoke-")
    owner = await asyncpg.create_pool(OWNER, min_size=1, max_size=2)
    pool = await settings.open_pool("smoke-submit")
    storage = CloudflareR2ObjectStorage(
        account_id=settings.r2_account_id, access_key_id=settings.r2_access_key_id,
        secret_access_key=settings.r2_secret_access_key, bucket=settings.r2_bucket,
        endpoint_url=settings.r2_endpoint,
    )
    keys = []
    proc = None
    try:
        user = await owner.fetchval("INSERT INTO users (email,password_hash) VALUES ($1,'x') RETURNING id",
                                    f"fixture-{uuid.uuid4()}@example.invalid")
        await record_consent(owner, user, REQUIRED_CONSENT_TYPE, REQUIRED_POLICY_VERSION, "testing")
        image = Path("/app/smoke/grace_hopper.jpg").read_bytes()
        queue = PostgresJobQueue(pool)
        svc = AnalysisSubmissionService(pool, usage_policy_service=UsagePolicyService(pool, FreeTierEntitlementService()),
            image_store=EphemeralAnalysisImageStore(storage), job_queue=queue, async_image_storage_enabled=True)
        request_id = str(uuid.uuid4())
        submission = await svc.submit(user, request_id, base64.b64encode(image).decode())
        row = await analysis_repository.get_request_by_id(pool, user, submission.analysis_request_id)
        key = row["image_object_key"]
        keys.append(key)
        assert await storage.exists(key), "submitted object missing"
        print("SMOKE_SUBMISSION_PASS", flush=True)
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "app.workers.analysis_worker")
        for _ in range(90):
            if proc.returncode is not None:
                raise RuntimeError("Analysis worker exited early")
            row = await analysis_repository.get_request_by_id(pool, user, submission.analysis_request_id)
            if row["status"] == "FAILED":
                raise RuntimeError("Analysis failed: " + str(row["error_code"]))
            if row["status"] == "COMPLETED" and not await storage.exists(key):
                job = await owner.fetchval("SELECT status FROM jobs WHERE request_id=$1", request_id)
                if job == "completed":
                    assert await analysis_repository.get_result(pool, user, submission.analysis_request_id) is not None
                    break
            await asyncio.sleep(1)
        else: raise RuntimeError("Analysis completion timeout")
        proc.terminate()
        assert await asyncio.wait_for(proc.wait(), 20) == 0
        proc = None
        print("SMOKE_ANALYSIS_AND_DELETE_PASS", flush=True)
        overdue = await analysis_repository.create_request(pool, user, str(uuid.uuid4()))
        expired_key = f"ephemeral-analysis/test/{uuid.uuid4()}.jpg"
        keys.append(expired_key)
        await storage.put(expired_key, image, content_type="image/jpeg")
        await analysis_repository.mark_queued(pool, user, overdue["id"], image_object_key=expired_key,
            image_expires_at=datetime.now(timezone.utc)-timedelta(minutes=5))
        assert await storage.exists(expired_key)
        cleanup = await asyncio.create_subprocess_exec(sys.executable, "-m", "app.workers.image_cleanup")
        assert await asyncio.wait_for(cleanup.wait(), 30) == 0
        row = await analysis_repository.get_request_by_id(pool,user,overdue["id"])
        assert row["image_object_key"] is None and not await storage.exists(expired_key)
        print("SMOKE_EXPIRED_CLEANUP_PASS", flush=True)
        print("SMOKE_ALL_PASS", flush=True)
    finally:
        if proc and proc.returncode is None:
            proc.terminate()
            try: await asyncio.wait_for(proc.wait(), 10)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        for key in keys:
            if await storage.exists(key):
                await storage.delete(key)
        await pool.close()
        await owner.close()

if __name__ == "__main__":
    cfg = Config("/app/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", OWNER)
    command.upgrade(cfg, "head")
    asyncio.run(asyncio.wait_for(main(), 180))
