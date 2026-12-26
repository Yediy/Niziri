"""Narrow worker startup and the full account reset path through a mocked
provider transport. All persisted records use disposable test DB/Redis.
"""
import asyncio
import builtins
import json
from urllib.parse import parse_qs, urlsplit
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.workers.reset_worker_settings import ResetWorkerSettings

PROD_ENV = {
    "ENVIRONMENT": "production",
    "DATABASE_URL": "postgresql://worker:credential@disposable-db.internal/skincare_test",
    "EMAIL_PROVIDER": "resend",
    "RESEND_API_KEY": "re_synthetic_fixture_no_external_send",
    "PASSWORD_RESET_EMAIL_DELIVERY_KEY": "disposable-reset-fixture-delivery-key-123456789",
    "PASSWORD_RESET_FROM_EMAIL": "support@niziri.com",
    "PASSWORD_RESET_URL_BASE": "https://niziri.com/reset-password",
}

@pytest.fixture
def isolated_worker(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for key in ("JWT_SECRET", "REDIS_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
                "REVENUECAT_API_KEY", "ACCOUNT_ONLY_BETA", "ALLOWED_ORIGINS"):
        monkeypatch.delenv(key, raising=False)
    for key, value in PROD_ENV.items():
        monkeypatch.setenv(key, value)
    original_import = builtins.__import__

    def forbid_api_settings(name, *args, **kwargs):
        if name in ("app.config", "app.db.connection"):
            raise AssertionError("Reset consumer must not load API settings or pool")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", forbid_api_settings)

@pytest.mark.parametrize("key,value", [
    ("DATABASE_URL", "postgresql://postgres:postgres@localhost/testdb"),
    ("EMAIL_PROVIDER", "none"),
    ("RESEND_API_KEY", " "),
    ("PASSWORD_RESET_EMAIL_DELIVERY_KEY", "short"),
    ("PASSWORD_RESET_URL_BASE", "http://niziri.com/reset-password"),
    ("PASSWORD_RESET_URL_BASE", "https://niziri.com/reset-password?bad=1"),
    ("PASSWORD_RESET_URL_BASE", "https://user:pass@niziri.com/reset-password"),
    ("PASSWORD_RESET_URL_BASE", "https://example.com/reset-password"),
])
def test_reset_worker_rejects_unsafe_config(isolated_worker, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError) as exc:
        ResetWorkerSettings()
    assert "re_synthetic_fixture_no_external_send" not in str(exc.value)

def test_reset_worker_entrypoint_uses_only_needed_runtime_credentials(isolated_worker, monkeypatch):
    import asyncpg
    from app.domain.transactional_email import ResendTransactionalEmailService
    from app.workers import password_reset_email_worker as worker
    pool = SimpleNamespace(close=AsyncMock())
    create_pool = AsyncMock(return_value=pool)
    monkeypatch.setattr(asyncpg, "create_pool", create_pool)
    loop = AsyncMock()
    monkeypatch.setattr(worker, "run_forever", loop)
    asyncio.run(worker._main())
    assert create_pool.await_args.kwargs["server_settings"] == {"application_name": "niziri-password-reset-worker"}
    assert create_pool.await_args.kwargs["dsn"] == PROD_ENV["DATABASE_URL"]
    assert isinstance(loop.await_args.args[2], ResendTransactionalEmailService)
    assert loop.await_args.args[3] == PROD_ENV["PASSWORD_RESET_EMAIL_DELIVERY_KEY"]
    pool.close.assert_awaited_once()

async def test_http_forgot_worker_retry_dedupe_then_password_reset(client, db_pool, app_db_pool, monkeypatch):
    from app.config import settings
    from app.domain.transactional_email import ResendTransactionalEmailService
    from app.queue.postgres_queue import PostgresJobQueue
    from app.workers.password_reset_email_worker import run_one_cycle

    # Representative canonical website route, not the unreadable live config.
    route = "https://niziri.com/reset-password"
    monkeypatch.setattr(settings, "password_reset_url_base", route)
    email = "reset-release-fixture@example.com"
    old_password, new_password = "fixture-password-old", "fixture-password-new"
    signup = await client.post("/signup", json={"email": email, "password": old_password})
    assert signup.status_code == 200

    calls, logical_deliveries = [], {}

    def fake_resend(request):
        assert str(request.url) == "https://api.resend.com/emails"
        payload = json.loads(request.content)
        assert payload["to"] == [email]
        key = request.headers["Idempotency-Key"]
        calls.append(key)
        if key not in logical_deliveries:
            # Simulate provider receipt followed by a lost/failed response.
            logical_deliveries[key] = payload
            return httpx.Response(503)
        assert payload == logical_deliveries[key]
        return httpx.Response(200, json={"id": "fixture-only"})

    provider = ResendTransactionalEmailService(
        api_key="fixture-only", from_email="support@niziri.com",
        transport=httpx.MockTransport(fake_resend),
    )
    queue = PostgresJobQueue(app_db_pool)
    response = await client.post("/password/forgot", json={"email": email})
    assert response.status_code == 200
    assert calls == []
    job = await db_pool.fetchrow("SELECT id,payload::text FROM jobs WHERE job_type='password_reset_email'")
    assert email not in job["payload"]
    assert route not in job["payload"]

    assert await run_one_cycle(queue, app_db_pool, provider, settings.password_reset_email_delivery_key)
    saved = await db_pool.fetchrow("SELECT status, attempt_count FROM jobs WHERE id=$1", job["id"])
    assert saved["status"] == "pending" and saved["attempt_count"] == 1
    # Advance only this disposable job's retry schedule; no production queue touched.
    await db_pool.execute("UPDATE jobs SET next_attempt_at=now()-interval '1 second' WHERE id=$1", job["id"])

    assert await run_one_cycle(queue, app_db_pool, provider, settings.password_reset_email_delivery_key)
    assert calls == [f"password-reset/{job['id']}"] * 2
    assert len(logical_deliveries) == 1
    saved = await db_pool.fetchrow("SELECT status,payload::text FROM jobs WHERE id=$1", job["id"])
    assert saved["status"] == "completed" and json.loads(saved["payload"]) == {"redacted": True}
    assert not await run_one_cycle(queue, app_db_pool, provider, settings.password_reset_email_delivery_key)
    body = next(iter(logical_deliveries.values()))["text"]
    link = body.split("Reset it here: ")[1].splitlines()[0]
    parts = urlsplit(link)
    assert parts.scheme == "https" and parts.hostname == "niziri.com" and parts.path == "/reset-password"
    token = parse_qs(parts.query)["token"][0]
    assert token not in job["payload"]
    assert (await client.post("/password/reset", json={"token": token, "new_password": new_password})).status_code == 200
    assert (await client.post("/password/reset", json={"token": token, "new_password": old_password})).status_code == 400
    assert (await client.post("/login", json={"email": email, "password": old_password})).status_code == 401
    assert (await client.post("/login", json={"email": email, "password": new_password})).status_code == 200

async def test_pending_reset_not_sent_after_account_deactivation(client, db_pool, app_db_pool):
    from app.config import settings
    from app.domain.transactional_email import InMemoryTransactionalEmailService
    from app.queue.postgres_queue import PostgresJobQueue
    from app.workers.password_reset_email_worker import run_one_cycle
    email = "disabled-reset-fixture@example.com"
    assert (await client.post("/signup", json={"email": email, "password": "fixture-password-old"})).status_code == 200
    assert (await client.post("/password/forgot", json={"email": email})).status_code == 200
    # Erasure starts with immediate account disable; no queued reset ought
    # to leave the service once that disable is already committed.
    await db_pool.execute("UPDATE users SET is_active=false WHERE email=$1", email)
    provider = InMemoryTransactionalEmailService()
    assert await run_one_cycle(PostgresJobQueue(app_db_pool), app_db_pool, provider, settings.password_reset_email_delivery_key)
    assert provider.sent == []
    saved = await db_pool.fetchrow("SELECT status,payload::text FROM jobs WHERE job_type='password_reset_email'")
    assert saved["status"] == "completed" and json.loads(saved["payload"]) == {"redacted": True}
