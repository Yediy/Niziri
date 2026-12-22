"""Executable disposable logical pg_dump/pg_restore rehearsal; never production.

Two independently started disposable local PostgreSQL servers:
  - application 127.0.0.1:55471 database skincare_restore (migrated, empty)
  - journal 127.0.0.1:55472 database erasure_journal (initialized, empty)
Local Redis 56381. Test roles and passwords use loopback-only trust. Run ONLY
after provisioning these servers yourself; accepts no external DSNs.
The script creates new database skincare_restore_replayed on the primary
server and refuses if it exists. It creates synthetic accounts ONLY.
No live R2 object; actual object deletion is a separate integration check.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import secrets
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
from httpx import ASGITransport, AsyncClient
from cryptography.fernet import Fernet

PRIMARY = "postgresql://postgres@127.0.0.1:55471/skincare_restore"
RESTORED = "postgresql://postgres@127.0.0.1:55471/skincare_restore_replayed"
JOURNAL_ADMIN = "postgresql://postgres@127.0.0.1:55472/erasure_journal"
APP = PRIMARY.replace("postgres@", "skincare_app@")
JOURNAL_API = JOURNAL_ADMIN.replace("postgres@", "restorejournalapi@")
JOURNAL_WORKER = JOURNAL_ADMIN.replace("postgres@", "restorejournalworker@")
GATE = secrets.token_urlsafe(32)
IDENTITY = "8e947206-ccfc-4b31-a5cc-6a6ee61369e8"
PASS = secrets.token_urlsafe(18)
TEST_ENV = {
    "DATABASE_URL": APP, "REDIS_URL": "redis://127.0.0.1:56381/1",
    "JWT_SECRET": secrets.token_urlsafe(48), "PASSWORD_RESET_EMAIL_DELIVERY_KEY": Fernet.generate_key().decode("ascii"),
    "RATE_LIMIT_AUTH_MAX":"50", "ENVIRONMENT": "staging", "ENABLE_DOCS": "false", "PRIVATE_PHOTO_BETA": "true",
    "ASYNC_IMAGE_STORAGE_ENABLED": "true",
    "ACCOUNT_ONLY_BETA": "false", "REVENUECAT_BILLING_ENABLED": "false",
    "PRIVATE_PHOTO_GATEWAY_TOKEN": GATE, "PRIVATE_PHOTO_ERASURE_INTAKE_ENABLED": "true",
    "R2_BUCKET": "niziri-analysis-staging-private", "R2_ACCOUNT_ID": "synthetic-not-used",
    "R2_ACCESS_KEY_ID": secrets.token_hex(16), "R2_SECRET_ACCESS_KEY": secrets.token_hex(32),
    "PHOTO_ERASURE_JOURNAL_URL": JOURNAL_API, "PHOTO_ERASURE_JOURNAL_IDENTITY": IDENTITY,
    "PHOTO_ERASURE_JOURNAL_KEY": os.environ["NIZIRI_RESTORE_FIXTURE_KEY"],
}
os.environ.update(TEST_ENV)
from pydantic import SecretStr
from app.main import app, lifespan, settings
from app.domain.photo_erasure_journal import get_journal, JournalUnavailable
from app.workers.image_cleanup import finalize_ready_photo_erasures, run_cleanup_sweep
from app.db.connection import get_db_pool
from app.db import analysis_repository

HEADERS = {"X-Niziri-Private-Gateway": GATE}


async def signup(client):
    email = f"restore-fixture-{uuid4().hex}@example.com"
    response = await client.post("/signup", headers=HEADERS, json={
        "email": email, "password": PASS, "age_18_or_older": True,
        "accepted_terms_version": "2.0", "acknowledged_privacy_version": "2.0",
    })
    assert response.status_code == 200, response.status_code
    account_id = UUID(response.json()["id"])
    response = await client.post("/login", headers=HEADERS, json={"email":email,"password":PASS})
    assert response.status_code == 200, response.status_code
    bearer = {**HEADERS, "Authorization": "Bearer "+response.json()["access_token"]}
    assert (await client.put("/profile", headers=bearer, json={"experience_level":"beginner"})).status_code == 200
    response = await client.get("/consent", headers=bearer)
    assert response.json()["photo_account_erasure_available"] is True
    return account_id,email,bearer


def journal_worker():
    return get_journal(SimpleNamespace(
        database_url=settings.database_url,
        photo_erasure_journal_url=SecretStr(JOURNAL_WORKER),
        photo_erasure_journal_key=settings.photo_erasure_journal_key,
        photo_erasure_journal_identity=settings.photo_erasure_journal_identity,
    ))


async def expect_startup_block():
    try:
        async with lifespan(app):
            raise AssertionError("Unsafe restored database was allowed to start")
    except JournalUnavailable:
        pass


async def main():
    owner = await asyncpg.connect(PRIMARY)
    ledger = await asyncpg.connect(JOURNAL_ADMIN)
    worker_api = await asyncpg.connect(JOURNAL_API)
    assert await owner.fetchval("SELECT count(*) FROM users") == 0, "requires empty synthetic app DB"
    assert await ledger.fetchval("SELECT count(*) FROM erasure_journal.entries") == 0, "requires empty synthetic journal"
    assert not await owner.fetchval("SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname='skincare_restore_replayed')")
    await owner.execute("CREATE ROLE restorefixtureeraser LOGIN IN ROLE skincare_photo_eraser")
    await owner.execute("CREATE ROLE restorefixturereplayer LOGIN IN ROLE skincare_photo_restore_replayer")
    eraser_dsn = PRIMARY.replace("postgres@", "restorefixtureeraser@")
    replayer_dsn = RESTORED.replace("postgres@", "restorefixturereplayer@")
    journal = get_journal(settings)
    with tempfile.TemporaryDirectory(prefix="niziri-restore-fixture-") as folder:
        snapshot = str(Path(folder)/"synthetic-backup.dump")
        async with lifespan(app):
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://fixture.test") as client:
                uid,email,bearer = await signup(client)
                other_uid,other_email,_ = await signup(client)
                assert (await client.post("/me/erasure",headers=bearer,json={"password":"wrong-synthetic"})).status_code == 403
                assert not await journal.entries()
                raw_key = "ephemeral-analysis/restore-fixture/"+uuid4().hex
                raw_request = await analysis_repository.create_request(get_db_pool(),uid,str(uuid4()))
                await analysis_repository.mark_queued(get_db_pool(),uid,raw_request["id"],
                    image_object_key=raw_key,image_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
                raw_store = SimpleNamespace(delete_if_confirmed=AsyncMock(return_value=False))
                subprocess.run(["pg_dump","--format=custom","--file="+snapshot,"--dbname="+PRIMARY],check=True)
                accepted = await client.post("/me/erasure",headers=bearer,json={"password":PASS})
                assert accepted.status_code == 202, accepted.text
                receipt = accepted.json()["receipt"]
                assert len(await journal.entries()) == 1
                row = (await journal.entries())[0]
                assert row.tag == journal.tag(uid) and str(uid) not in row.tag
                assert (await client.get("/me",headers=bearer)).status_code == 401
                try:
                    await worker_api.execute("DELETE FROM erasure_journal.entries")
                    raise AssertionError("Journal API can delete")
                except asyncpg.InsufficientPrivilegeError:
                    pass
                try:
                    await worker_api.execute("UPDATE erasure_journal.control SET locked=false")
                    raise AssertionError("Journal API can unlock restore")
                except asyncpg.InsufficientPrivilegeError:
                    pass
                try:
                    await worker_api.fetchval("SELECT erasure_journal.mark_completed($1,$2)",UUID(IDENTITY),row.tag)
                    raise AssertionError("Journal API can mark completed")
                except asyncpg.InsufficientPrivilegeError:
                    pass
                # Explicit accelerated fixture-only timestamp: no real records.
                await owner.execute("UPDATE photo_account_erasure SET requested_at=now()-interval '61 minutes' WHERE user_id=$1",uid)
                assert (await run_cleanup_sweep(get_db_pool(),raw_store,private_photo_dsn=settings.database_url)).failed == 1
                assert await finalize_ready_photo_erasures(eraser_dsn,journal=journal_worker()) == 0
                raw_store.delete_if_confirmed.return_value = True
                assert (await run_cleanup_sweep(get_db_pool(),raw_store,private_photo_dsn=settings.database_url)).deleted == 1
                assert await finalize_ready_photo_erasures(eraser_dsn,journal=journal_worker()) == 1
                assert await owner.fetchval("SELECT count(*) FROM users WHERE id=$1",uid) == 0
                assert (await client.get("/me/erasure",headers={**HEADERS,"X-Niziri-Erasure-Receipt":receipt})).json() == {"status":"complete"}
                assert (await journal.entries())[0].completed
                assert (await client.get("/me/erasure",headers={**HEADERS,"X-Niziri-Erasure-Receipt":"x"*43})).status_code == 404
                good_dsn = settings.photo_erasure_journal_url
                settings.photo_erasure_journal_url = SecretStr("postgresql://restorejournalapi@127.0.0.1:1/erasure_journal")
                assert (await client.get("/me/erasure",headers={**HEADERS,"X-Niziri-Erasure-Receipt":receipt})).status_code == 503
                settings.photo_erasure_journal_url = good_dsn
                assert (await client.get("/me/erasure",headers={**HEADERS,"X-Niziri-Erasure-Receipt":receipt})).json() == {"status":"complete"}
                assert await ledger.fetchval("SELECT erasure_journal.purge_completed($1,now())",UUID(IDENTITY)) == 0
                assert await owner.fetchval("SELECT count(*) FROM users WHERE id=$1",other_uid) == 1
                try:
                    await ledger.fetchval("SELECT erasure_journal.begin_restore($1,now()-interval '31 days')",UUID(IDENTITY))
                    raise AssertionError("Old snapshot admitted")
                except asyncpg.RaiseError:
                    pass
                assert await ledger.fetchval("SELECT erasure_journal.begin_restore($1,now()-interval '1 minute')",UUID(IDENTITY))
                assert not await ledger.fetchval("SELECT erasure_journal.finish_restore($1,true)",UUID(IDENTITY))
                assert (await client.get("/health/ready")).status_code == 503
                assert (await client.post("/login",headers=HEADERS,json={"email":other_email,"password":PASS})).status_code == 503
        await owner.execute("CREATE DATABASE skincare_restore_replayed")
        subprocess.run(["pg_restore","--exit-on-error","--dbname="+RESTORED,snapshot],check=True)
        restored = await asyncpg.connect(RESTORED)
        assert await restored.fetchval("SELECT is_active FROM users WHERE id=$1",uid)
        assert await restored.fetchval("SELECT count(*) FROM photo_account_erasure") == 0
        assert await restored.fetchval("SELECT image_object_key FROM analysis_requests WHERE id=$1",raw_request["id"]) == raw_key
        settings.database_url = APP.replace("skincare_restore","skincare_restore_replayed")
        settings.redis_url = "redis://127.0.0.1:56381/2"
        await expect_startup_block()
        # Even inadvertent owner unlock cannot boot a pre-erasure snapshot.
        await ledger.execute("UPDATE erasure_journal.control SET locked=false")
        await expect_startup_block()
        await ledger.execute("UPDATE erasure_journal.control SET locked=true")
        replay_worker = await asyncpg.connect(replayer_dsn)
        app_conn = await asyncpg.connect(settings.database_url)
        try:
            await app_conn.fetchval("SELECT public.replay_photo_erasure($1,$2,$3)",journal.key.hex(),row.tag,row.receipt_hash)
            raise AssertionError("App role can replay arbitrary erasure")
        except asyncpg.InsufficientPrivilegeError:
            pass
        finally:
            await app_conn.close()
        await journal.require_locked()
        assert await replay_worker.fetchval("SELECT public.replay_photo_erasure($1,$2,$3)",journal.key.hex(),row.tag,row.receipt_hash)
        try:
            await replay_worker.fetchval("SELECT public.replay_photo_erasure($1,$2,$3)",journal.key.hex(),row.tag,"a"*64)
            raise AssertionError("Stale receipt accepted")
        except asyncpg.RaiseError:
            pass
        assert not await restored.fetchval("SELECT is_active FROM users WHERE id=$1",uid)
        assert await restored.fetchval("SELECT count(*) FROM refresh_tokens WHERE user_id=$1 AND revoked_at IS NULL",uid) == 0
        await journal.assert_available(replay_worker,allow_locked=True)
        try:
            await journal.assert_available(replay_worker,strict=True,allow_locked=True)
            raise AssertionError("Strict verification passed before relational erasure")
        except JournalUnavailable:
            pass
        # Idempotent replay, only then synthetic fixture time acceleration.
        assert await replay_worker.fetchval("SELECT public.replay_photo_erasure($1,$2,$3)",journal.key.hex(),row.tag,row.receipt_hash)
        await restored.execute("UPDATE photo_account_erasure SET requested_at=now()-interval '61 minutes' WHERE user_id=$1",uid)
        assert await finalize_ready_photo_erasures(replayer_dsn,journal=journal_worker(),replay=True) == 0
        raw_pool = await asyncpg.create_pool(settings.database_url)
        try:
            raw_store.delete_if_confirmed.return_value = True
            assert (await run_cleanup_sweep(raw_pool,raw_store,private_photo_dsn=settings.database_url)).deleted == 1
        finally:
            await raw_pool.close()
        assert await finalize_ready_photo_erasures(replayer_dsn,
                                                   journal=journal_worker(),replay=True) == 1
        await journal.assert_available(replay_worker,strict=True,allow_locked=True)
        assert await restored.fetchval("SELECT count(*) FROM users WHERE id=$1",uid) == 0
        assert await restored.fetchval("SELECT count(*) FROM user_profiles WHERE user_id=$1",uid) == 0
        assert await restored.fetchval("SELECT count(*) FROM analysis_requests WHERE user_id=$1",uid) == 0
        assert await restored.fetchval("SELECT count(*) FROM refresh_tokens WHERE user_id=$1",uid) == 0
        assert await restored.fetchval("SELECT count(*) FROM users WHERE id=$1",other_uid) == 1
        assert not await replay_worker.fetchval("SELECT public.replay_photo_erasure($1,$2,$3)",journal.key.hex(),row.tag,row.receipt_hash)
        await replay_worker.close()
        await restored.close()
        # Still locked even after successful database replay.
        await expect_startup_block()
        # Test only: raw photo storage was mocked; simulate elapsed 24h owner timer.
        await ledger.execute("UPDATE erasure_journal.control SET restore_started_at=now()-interval '25 hours'")
        assert await ledger.fetchval("SELECT erasure_journal.finish_restore($1,true)",UUID(IDENTITY))
        async with lifespan(app):
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://fixture.test") as client:
                assert (await client.post("/login",headers=HEADERS,json={"email":email,"password":PASS})).status_code == 401
                assert (await client.get("/me",headers=bearer)).status_code == 401
                assert (await client.post("/login",headers=HEADERS,json={"email":other_email,"password":PASS})).status_code == 200
                assert (await client.get("/me/erasure",headers={**HEADERS,"X-Niziri-Erasure-Receipt":receipt})).json() == {"status":"complete"}
                # Wrong independent journal identity fails closed; no data leak.
                old_identity = settings.photo_erasure_journal_identity
                settings.photo_erasure_journal_identity = str(uuid4())
                assert (await client.get("/health/ready")).status_code == 503
                settings.photo_erasure_journal_identity = old_identity
                old_key = settings.photo_erasure_journal_key
                settings.photo_erasure_journal_key = SecretStr(secrets.token_hex(32))
                assert (await client.get("/health/ready")).status_code == 503
                settings.photo_erasure_journal_key = old_key
                # Simulate authenticated journal commit followed by lost main DB
                # transaction; running service must deny before exposing any data.
                lost_uid,_,lost_bearer = await signup(client)
                await journal.record(lost_uid,"e"*64)
                assert (await client.get("/me",headers=lost_bearer)).status_code == 503
                assert (await client.get("/health/ready")).status_code == 503
        await expect_startup_block()
        # Explicit fixture-only retention age; incomplete entries shall never purge.
        await ledger.execute("UPDATE erasure_journal.entries SET requested_at=now()-interval '32 days',completed_at=now()-interval '31 days' WHERE completed_at IS NOT NULL")
        await ledger.execute("INSERT INTO erasure_journal.entries(tag,receipt_hash,requested_at) VALUES($1,$2,now()-interval '40 days')","b"*64,"c"*64)
        assert await ledger.fetchval("SELECT erasure_journal.purge_completed($1,now()-interval '30 days')",UUID(IDENTITY)) == 1
        assert await ledger.fetchval("SELECT count(*) FROM erasure_journal.entries WHERE completed_at IS NULL") == 2
        print("PASS: two independent PG clusters, HTTP intake/privilege checks, real pg_dump/pg_restore, lock + restored account startup denial, idempotent replay, scoped hard deletion, preserved unrelated account + receipt, missing-identity fail-closed")
    await owner.close()
    await ledger.close()
    await worker_api.close()


if __name__ == "__main__":
    asyncio.run(main())
