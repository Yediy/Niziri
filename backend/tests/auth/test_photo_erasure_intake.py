"""Disposable real Postgres/RLS and Redis tests for disabled-by-default intake."""
import hashlib
from uuid import UUID, uuid4

import pytest

from app.config import settings


@pytest.fixture
def private_headers(monkeypatch):
    from pydantic import SecretStr
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from app.domain import photo_erasure_journal
    monkeypatch.setattr(photo_erasure_journal, "get_journal",
                        lambda _: SimpleNamespace(record=AsyncMock()))

    token = "synthetic-private-gateway-token-for-integration"
    monkeypatch.setattr(settings, "private_photo_beta", True)
    monkeypatch.setattr(settings, "private_photo_erasure_intake_enabled", True)
    monkeypatch.setattr(settings, "private_photo_gateway_token", SecretStr(token))
    return {"X-Niziri-Private-Gateway": token}


@pytest.mark.asyncio
async def test_private_erasure_intake_revokes_and_never_claims_completion(client, db_pool, app_db_pool, private_headers):
    password = "synthetic-disposable-password"
    email = f"qa-{uuid4().hex}@example.com"
    payload = {"email": email, "password": password, "age_18_or_older": True}
    sign_up = await client.post("/signup", headers=private_headers, json=payload)
    assert sign_up.status_code == 422
    assert await db_pool.fetchval("SELECT count(*) FROM users WHERE email = $1", email) == 0
    sign_up = await client.post("/signup", headers=private_headers, json={
        **payload, "accepted_terms_version": "2.0", "acknowledged_privacy_version": "2.0",
    })
    assert sign_up.status_code == 200, sign_up.text
    user_id = UUID(sign_up.json()["id"])
    legal = await db_pool.fetchrow(
        "SELECT accepted_terms_version, acknowledged_privacy_version, signup_acknowledged_at FROM users WHERE id=$1",
        user_id,
    )
    assert legal["accepted_terms_version"] == legal["acknowledged_privacy_version"] == "2.0"
    assert legal["signup_acknowledged_at"]

    login = await client.post("/login", headers=private_headers, json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    access = {**private_headers, "Authorization": f"Bearer {login.json()['access_token']}"}

    # Duplicate same-version grants must not survive one withdrawal.
    consent = {"consent_type": "facial_analysis", "policy_version": "2.0",
               "purpose": "disposable synthetic QA", "age_18_or_older": True}
    for _ in range(2):
        assert (await client.post("/consent", headers=access, json=consent)).status_code == 200
    assert (await client.get("/consent", headers=access)).json()["has_valid_consent"]
    assert (await client.post("/consent/withdraw", headers=access, json={})).status_code == 200
    assert not (await client.get("/consent", headers=access)).json()["has_valid_consent"]
    assert (await client.post("/consent/withdraw", headers=access, json={})).status_code == 404

    rejected = await client.post("/me/erasure", headers=access, json={"password": "incorrect-disposable"})
    assert rejected.status_code == 403, rejected.text
    assert await db_pool.fetchval("SELECT is_active FROM users WHERE id=$1", user_id)
    assert await db_pool.fetchval("SELECT count(*) FROM photo_account_erasure WHERE user_id=$1", user_id) == 0

    accepted = await client.post("/me/erasure", headers=access, json={"password": password})
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["status"] == "pending"
    assert accepted.headers["Cache-Control"] == "private, no-store"
    receipt = accepted.json()["receipt"]
    stored = await db_pool.fetchrow("SELECT * FROM photo_account_erasure WHERE user_id=$1", user_id)
    assert stored["receipt_hash"] == hashlib.sha256(receipt.encode()).hexdigest()
    assert stored["completed_at"] is None
    assert await db_pool.fetchval("SELECT count(*) FROM refresh_tokens WHERE user_id=$1 AND revoked_at IS NULL", user_id) == 0
    assert (await client.get("/me", headers=access)).status_code == 401
    assert (await client.post("/refresh", headers=private_headers, json={"refresh_token": login.json()["refresh_token"]})).status_code == 401
    assert (await client.post("/login", headers=private_headers, json={"email": email, "password": password})).status_code == 401

    status_headers = {**private_headers, "X-Niziri-Erasure-Receipt": receipt}
    status = await client.get("/me/erasure", headers=status_headers)
    assert status.json() == {"status": "pending"}
    assert (await client.get("/me/erasure", headers=private_headers)).status_code == 404
    with pytest.raises(Exception, match="permission denied"):
        await app_db_pool.fetch("SELECT * FROM photo_account_erasure")


@pytest.mark.asyncio
async def test_private_cleanup_retry_and_erasure_are_fenced(client, db_pool, app_db_pool, private_headers):
    from datetime import datetime, timedelta, timezone
    from secrets import token_hex
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from urllib.parse import quote, urlsplit, urlunsplit

    import asyncpg

    from app.db import analysis_repository
    from app.db.private_photo_gate import private_photo_operation
    from app.workers.image_cleanup import finalize_ready_photo_erasures, run_cleanup_sweep
    from tests.conftest import APP_DATABASE_URL

    password = "synthetic-disposable-password"
    account_a, account_b = [await db_pool.fetchval(
        "INSERT INTO users (email, password_hash) VALUES ($1, 'unused') RETURNING id",
        f"qa-erasure-{uuid4().hex}@example.com",
    ) for _ in range(2)]
    # Configure the test account via the same bcrypt representation login uses.
    from app.security.passwords import hash_password
    await db_pool.execute("UPDATE users SET password_hash=$2 WHERE id=$1", account_a, hash_password(password))
    email = await db_pool.fetchval("SELECT email FROM users WHERE id=$1", account_a)
    login = await client.post("/login", headers=private_headers, json={"email": email, "password": password})
    bearer = {**private_headers, "Authorization": f"Bearer {login.json()['access_token']}"}

    request_id = str(uuid4())
    analysis = await analysis_repository.create_request(app_db_pool, account_a, request_id)
    key = f"ephemeral-analysis/synthetic/{uuid4()}"
    await analysis_repository.mark_queued(
        app_db_pool, account_a, analysis["id"], image_object_key=key,
        image_expires_at=datetime.now(timezone.utc)-timedelta(minutes=1),
    )
    await db_pool.execute(
        """INSERT INTO jobs (job_type, request_id, payload)
           VALUES ('analysis', $1, jsonb_build_object('user_id',$2::text,'analysis_request_id',$3::text))""",
        request_id, str(account_a), str(analysis["id"]),
    )
    client_receipt = "x" * 43  # deterministic, synthetic only
    accepted = await client.post("/me/erasure", headers=bearer,
                                 json={"password": password, "receipt": client_receipt})
    assert accepted.status_code == 202 and accepted.json()["receipt"] == client_receipt
    await db_pool.execute(
        "UPDATE photo_account_erasure SET requested_at=now()-interval '61 minutes' WHERE user_id=$1",
        account_a,
    )
    worker = f"niz_test_eraser_{uuid4().hex}"
    # Hosted Postgres requires password authentication even for disposable
    # roles. Generate a test-only password and preserve the DSN's host,
    # database and options rather than string-replacing the app credentials.
    worker_password = token_hex(32)
    app_dsn = urlsplit(APP_DATABASE_URL)
    host = app_dsn.netloc.rsplit("@", 1)[-1]
    worker_dsn = urlunsplit(app_dsn._replace(
        netloc=f"{quote(worker, safe='')}:{quote(worker_password, safe='')}@{host}",
    ))
    # Both role and password contain only safe identifier/hex characters.
    await db_pool.execute(
        f"CREATE ROLE {worker} LOGIN IN ROLE skincare_photo_eraser PASSWORD '{worker_password}'"
    )
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app_db_pool.fetchval("SELECT public.finalize_photo_erasure($1)", account_a)
        r2 = SimpleNamespace(delete_if_confirmed=AsyncMock(return_value=False))
        failed = await run_cleanup_sweep(app_db_pool, r2, private_photo_dsn=APP_DATABASE_URL)
        assert failed.failed == 1
        assert await finalize_ready_photo_erasures(worker_dsn) == 0
        assert await db_pool.fetchval("SELECT image_object_key FROM analysis_requests WHERE id=$1", analysis["id"]) == key

        r2.delete_if_confirmed.return_value = True
        async with private_photo_operation(APP_DATABASE_URL, account_a):
            busy = await run_cleanup_sweep(app_db_pool, r2, private_photo_dsn=APP_DATABASE_URL)
            assert busy.attempted == 0
            assert await finalize_ready_photo_erasures(worker_dsn) == 0

        assert (await run_cleanup_sweep(app_db_pool, r2, private_photo_dsn=APP_DATABASE_URL)).deleted == 1
        # Even after storage confirmation, active CV or PUT fences prevent
        # database erasure and receipt completion.
        async with private_photo_operation(APP_DATABASE_URL, account_a):
            assert await finalize_ready_photo_erasures(worker_dsn) == 0
        assert await finalize_ready_photo_erasures(worker_dsn) == 1
        assert await finalize_ready_photo_erasures(worker_dsn) == 0
        assert await db_pool.fetchval("SELECT count(*) FROM users WHERE id=$1", account_a) == 0
        assert await db_pool.fetchval("SELECT count(*) FROM users WHERE id=$1", account_b) == 1
        assert await db_pool.fetchval("SELECT count(*) FROM jobs WHERE request_id=$1", request_id) == 0
        assert await db_pool.fetchval("SELECT user_id FROM photo_account_erasure WHERE receipt_hash=$1",
                                     hashlib.sha256(client_receipt.encode()).hexdigest()) is None
        status = await client.get("/me/erasure", headers={
            **private_headers, "X-Niziri-Erasure-Receipt": client_receipt,
        })
        assert status.json() == {"status": "complete"}
    finally:
        await db_pool.execute(f"DROP ROLE {worker}")
