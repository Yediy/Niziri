"""Consumes `revenuecat_webhook` jobs enqueued by
app/api/v2/webhooks.py, running
app/domain/revenuecat_entitlement_processor.py::process_webhook_event
for each one. Entry point:

    python -m app.workers.revenuecat_webhook_worker

Same claim -> process -> acknowledge/fail(retryable) shape as
app/workers/analysis_worker.py, deliberately without a heartbeat loop:
unlike a CV pipeline run, processing one webhook event is a handful of
fast Postgres statements, well inside the default claim visibility
window, so there is no long-running claim to protect against
reclaiming.
"""
import asyncio
import logging

from uuid import UUID

from app.domain.revenuecat_entitlement_processor import WebhookEventNotFoundError, process_webhook_event
from app.observability import events as observability_events
from app.queue.base import Job, JobLeaseLostError, JobNotFoundError, JobQueue

logger = logging.getLogger(__name__)

REVENUECAT_WEBHOOK_JOB_TYPE = "revenuecat_webhook"
CLAIM_VISIBILITY_TIMEOUT_SECONDS = 60
EMPTY_QUEUE_POLL_INTERVAL_SECONDS = 2.0


async def _process_job(job: Job, job_queue: JobQueue, pool, *, entitlement_identifier=None) -> None:
    webhook_event_id = UUID(job.payload["webhook_event_id"])
    try:
        await process_webhook_event(pool, webhook_event_id, entitlement_identifier=entitlement_identifier)
        await job_queue.acknowledge(job.id, job.claim_token)
        logger.info("revenuecat_webhook_worker: job=%s webhook_event_id=%s completed", job.id, webhook_event_id)
    except WebhookEventNotFoundError:
        # The referenced revenuecat_webhook_events row doesn't exist --
        # cannot happen for a job this route itself just enqueued
        # inside the same transaction as the row insert, so retrying
        # will not change the outcome.
        await job_queue.fail(job.id, job.claim_token, "WEBHOOK_EVENT_NOT_FOUND", retryable=False)
        logger.error("revenuecat_webhook_worker: job=%s webhook_event_id=%s not found", job.id, webhook_event_id)
    except JobLeaseLostError:
        # System Integrity Gate V1: this job's lease already expired
        # and was reclaimed by a newer worker -- STALE ATTEMPT /
        # ABANDON, same as app/workers/analysis_worker.py. No further
        # compensation; the newer worker owns this job's outcome.
        logger.warning(
            "revenuecat_webhook_worker: job=%s webhook_event_id=%s abandoned -- lease lost",
            job.id, webhook_event_id,
        )
    except Exception as e:
        try:
            is_terminal = await job_queue.fail(job.id, job.claim_token, f"{e.__class__.__name__}", retryable=True)
        except JobLeaseLostError:
            logger.warning(
                "revenuecat_webhook_worker: job=%s webhook_event_id=%s abandoned -- lease lost while reporting failure",
                job.id, webhook_event_id,
            )
            return
        logger.warning(
            "revenuecat_webhook_worker: job=%s webhook_event_id=%s failed terminal=%s",
            job.id, webhook_event_id, is_terminal, exc_info=True,
        )
        if is_terminal:
            observability_events.revenuecat_event_failed(event_type="UNKNOWN", error_code="PROCESSING_EXHAUSTED")


async def run_one_cycle(job_queue: JobQueue, pool, *, entitlement_identifier=None) -> bool:
    job = await job_queue.claim(REVENUECAT_WEBHOOK_JOB_TYPE, visibility_timeout_seconds=CLAIM_VISIBILITY_TIMEOUT_SECONDS)
    if job is None:
        return False
    await _process_job(job, job_queue, pool, entitlement_identifier=entitlement_identifier)
    return True


async def run_forever(job_queue: JobQueue, pool, *, poll_interval_seconds: float = EMPTY_QUEUE_POLL_INTERVAL_SECONDS, entitlement_identifier=None) -> None:
    while True:
        claimed = await run_one_cycle(job_queue, pool, entitlement_identifier=entitlement_identifier)
        if not claimed:
            await asyncio.sleep(poll_interval_seconds)


def _worker_config(environ):
    """Standalone worker requires only the billing DSN and entitlement key."""
    from urllib.parse import urlsplit, unquote

    if environ.get("REVENUECAT_BILLING_ENABLED", "").strip().lower() != "true":
        raise RuntimeError("RevenueCat billing worker is disabled")
    if environ.get("ENVIRONMENT", "").strip().lower() not in ("production", "staging"):
        raise RuntimeError("Billing worker requires an explicit production or staging environment")
    dsn = environ.get("REVENUECAT_BILLING_DATABASE_URL", "")
    lookup = environ.get("REVENUECAT_ENTITLEMENT_ID", "").strip()
    try:
        parsed = urlsplit(dsn)
        valid = (parsed.scheme in ("postgres", "postgresql")
                 and unquote(parsed.username or "") == "skincare_billing_runtime"
                 and bool(parsed.password) and bool(parsed.hostname)
                 and parsed.path not in ("", "/"))
        # Parse port now rather than letting asyncpg report a credential-bearing DSN.
        _ = parsed.port
    except ValueError:
        valid = False
    if not valid or not lookup or "skincare_billing_dev_only" in dsn.lower():
        raise RuntimeError("Billing worker requires a dedicated runtime DSN and entitlement")
    return dsn, lookup


async def _validate_billing_role(pool):
    # Confirm the login is the intended narrowly privileged member, not the
    # NOLOGIN group or the database owner/superuser.
    async with pool.acquire() as conn:
        valid = await conn.fetchval("""
            SELECT current_user = 'skincare_billing_runtime'
                AND EXISTS (
                    SELECT 1 FROM pg_roles
                    WHERE rolname = current_user AND rolcanlogin AND rolinherit
                    AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)
                )
                AND EXISTS (
                    SELECT 1 FROM pg_roles
                    WHERE rolname = 'skincare_billing' AND NOT rolcanlogin
                    AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)
                )
                AND pg_has_role(current_user, 'skincare_billing', 'USAGE')
                AND NOT EXISTS (
                    SELECT 1 FROM pg_auth_members m
                    JOIN pg_roles member ON member.oid = m.member
                    JOIN pg_roles parent ON parent.oid = m.roleid
                    WHERE (member.rolname = current_user AND parent.rolname <> 'skincare_billing')
                       OR member.rolname = 'skincare_billing'
                )
                AND NOT has_table_privilege(current_user, 'public.analysis_requests', 'SELECT,INSERT,UPDATE,DELETE')
                AND NOT has_table_privilege(current_user, 'public.user_profiles', 'SELECT,INSERT,UPDATE,DELETE')
                AND NOT has_table_privilege(current_user, 'public.users', 'INSERT,UPDATE,DELETE')

        """)
    if not valid:
        raise RuntimeError("Billing worker database role validation failed")


async def _main() -> None:
    """Only the dedicated billing login can reach the billing jobs queue."""
    import os
    import asyncpg
    from app.queue.postgres_queue import PostgresJobQueue

    dsn, lookup = _worker_config(os.environ)
    # The worker polls serially, so a one/two-connection pool is sufficient.
    # The API keeps its existing pool and configuration independently.
    try:
        pool = await asyncpg.create_pool(
            dsn=dsn, min_size=1, max_size=2, timeout=10, command_timeout=30,
            server_settings={"application_name": "skincare-app-billing-worker"},
        )
    except Exception:
        raise RuntimeError("Billing worker database connection failed") from None
    try:
        await _validate_billing_role(pool)
        logger.info("revenuecat_webhook_worker: starting main loop")
        await run_forever(PostgresJobQueue(pool), pool, entitlement_identifier=lookup)
    finally:
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_main())
