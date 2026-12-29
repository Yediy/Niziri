"""Opt-in local-only PostgreSQL smoke. Requires fresh empty throwaway DB.
Never run against Railway or any remote database. Run from backend/ with
PYTHONPATH=. and BILLING_TEST_ADMIN_DSN set to the disposable local DSN.
Requires asyncpg and the existing migration dependencies. No live API or photo.
"""
import asyncio, os, secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from urllib.parse import urlsplit
import asyncpg
from alembic.config import Config
from alembic import command
from app.workers.revenuecat_webhook_worker import _worker_config, _validate_billing_role, run_one_cycle
from app.db import revenuecat_repository as repo
from app.queue.postgres_queue import PostgresJobQueue

admin_dsn=os.environ["BILLING_TEST_ADMIN_DSN"]
endpoint=urlsplit(admin_dsn)
if (endpoint.scheme not in ("postgresql", "postgres")
        or endpoint.hostname!="127.0.0.1"
        or endpoint.path!="/skincare_billing_rehearsal"
        or not endpoint.port or endpoint.port < 1024
        or endpoint.username!="postgres"
        or not endpoint.password
        or endpoint.query or endpoint.fragment
        or os.environ.get("ENVIRONMENT")!="staging"
        or not __debug__
        or os.environ.get("BILLING_REHEARSAL_ALLOW_DISPOSABLE")!="true"):
    raise RuntimeError("Explicit disposable loopback PostgreSQL rehearsal required")

ordinary_dsn=os.environ["BILLING_TEST_ORDINARY_DSN"]
ordinary_endpoint=urlsplit(ordinary_dsn)
if (ordinary_endpoint.scheme not in ("postgresql", "postgres")
        or ordinary_endpoint.hostname!=endpoint.hostname
        or ordinary_endpoint.port!=endpoint.port
        or ordinary_endpoint.path!=endpoint.path
        or ordinary_endpoint.username!="skincare_app"
        or not ordinary_endpoint.password
        or ordinary_endpoint.query or ordinary_endpoint.fragment):
    raise RuntimeError("Explicit ordinary role disposable loopback DSN required")

async def require_empty_db():
    conn=await asyncpg.connect(admin_dsn)
    try:
        if await conn.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname='public'"):
            raise RuntimeError("Rehearsal database must be empty")
    finally:
        await conn.close()
asyncio.run(require_empty_db())
cfg=Config("alembic.ini"); cfg.set_main_option("sqlalchemy.url", admin_dsn); command.upgrade(cfg,"head")
async def main():
    admin=await asyncpg.create_pool(admin_dsn,min_size=1,max_size=2)
    runtime_pass=secrets.token_hex(32)
    dsn=f"postgresql://skincare_billing_runtime:{runtime_pass}@127.0.0.1:{endpoint.port}/skincare_billing_rehearsal"
    await admin.execute(f"CREATE ROLE skincare_billing_runtime LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{runtime_pass}'")
    await admin.execute("GRANT skincare_billing TO skincare_billing_runtime")
    assert await admin.fetchval("SELECT NOT rolcanlogin FROM pg_roles WHERE rolname='skincare_billing'")
    assert await admin.fetchval("SELECT version_num FROM alembic_version")=="87d41b9a264e";print("PASS all migrations reached intended head and group NOLOGIN")
    try: await asyncpg.connect(dsn.replace(runtime_pass, "wrong"),timeout=2)
    except asyncpg.InvalidPasswordError: print("PASS SCRAM authentication rejects wrong password")
    else: raise AssertionError("wrong password accepted")
    env={"ENVIRONMENT":"staging","REVENUECAT_BILLING_ENABLED":"true","REVENUECAT_BILLING_DATABASE_URL":dsn,"REVENUECAT_ENTITLEMENT_ID":"niziri"}
    worker_dsn,key=_worker_config(env)
    bp=await asyncpg.create_pool(worker_dsn,min_size=1,max_size=2)
    ap=await asyncpg.create_pool(ordinary_dsn,min_size=1,max_size=2)
    try:
        await _validate_billing_role(bp);print("PASS actual restricted role startup")
        try: await _validate_billing_role(ap)
        except RuntimeError: print("PASS wrong ordinary role refused")
        else: raise AssertionError("ordinary role accepted")
        user=await admin.fetchval("INSERT INTO users(email,password_hash) VALUES ($1,'synthetic-only') RETURNING id",f"fixture-{uuid4()}@example.com")
        q=PostgresJobQueue(bp); ordinary=PostgresJobQueue(ap)
        await ordinary.enqueue("analysis",{"user_id":str(user)},request_id="synthetic-analysis")
        assert await q.claim("analysis") is None
        event_id=str(uuid4()); now=datetime.now(timezone.utc)
        payload={"api_version":"1.0","event":{"id":event_id,"type":"INITIAL_PURCHASE","app_user_id":str(user),"environment":"SANDBOX","event_timestamp_ms":int(now.timestamp()*1000),"entitlement_ids":["niziri"],"expiration_at_ms":int((now+timedelta(days=30)).timestamp()*1000)}}
        async def ingest():
            recorded=await repo.record_event(bp,revenuecat_event_id=event_id,event_type="INITIAL_PURCHASE",app_user_id=str(user),environment="SANDBOX",event_timestamp=now,payload_json=payload)
            job=await q.enqueue("revenuecat_webhook",{"webhook_event_id":str(recorded.id)},request_id=f"revenuecat:{event_id}")
            return recorded,job
        rec,job=await ingest()
        assert rec.is_new
        assert await ordinary.claim("revenuecat_webhook") is None
        try: await ordinary.enqueue("revenuecat_webhook",{"webhook_event_id":str(rec.id)},request_id="forbidden")
        except asyncpg.InsufficientPrivilegeError: print("PASS ordinary role denied billing queue mutation")
        else: raise AssertionError("ordinary role enqueued billing job")
        assert await run_one_cycle(q,bp,entitlement_identifier=key)
        row=await repo.get_entitlement(bp,user,"niziri","revenuecat","SANDBOX"); assert row["status"]=="ACTIVE"
        assert await admin.fetchval("SELECT status FROM jobs WHERE id=$1",job.id)=="completed"
        assert (await repo.get_event(bp,rec.id))["processing_status"]=="PROCESSED"; print("PASS real event through job to lowercase entitlement projection and ack")
        rec2,job2=await ingest(); assert not rec2.is_new and rec2.id==rec.id and job2.id==job.id
        assert not await run_one_cycle(q,bp,entitlement_identifier=key)
        assert await admin.fetchval("SELECT count(*) FROM revenuecat_webhook_events")==1
        assert await admin.fetchval("SELECT count(*) FROM user_entitlements")==1
        assert await admin.fetchval("SELECT count(*) FROM jobs WHERE job_type='revenuecat_webhook'")==1
        print("PASS duplicate delivery idempotent")
        for table in ("user_profiles","analysis_requests"):
            try: await bp.fetch(f"SELECT * FROM {table} LIMIT 1")
            except asyncpg.InsufficientPrivilegeError: pass
            else: raise AssertionError("billing role accessed photos/profiles")
        print("PASS role denied photos/profiles and analysis jobs")
    finally: await ap.close(); await bp.close(); await admin.close()
asyncio.run(main())
