from uuid import UUID

from app.config import settings


def enable_staging_erasure(monkeypatch):
    monkeypatch.setattr(settings, "environment", "staging")
    monkeypatch.setattr(settings, "account_only_beta", True)
    monkeypatch.setattr(settings, "async_image_storage_enabled", False)
    monkeypatch.setattr(settings, "revenuecat_billing_enabled", False)


async def signup(client, email):
    credentials = {"email": email, "password": "testing-only-123"}
    created = await client.post("/signup", json=credentials)
    assert created.status_code in {200, 201}, created.text
    tokens = (await client.post("/login", json=credentials)).json()
    return UUID(created.json()["id"]), tokens, {"Authorization": "Bearer " + tokens["access_token"]}


async def seed_reset(pool, user_id, label):
    await pool.execute(
        "INSERT INTO password_reset_tokens(user_id,token_hash,expires_at) VALUES($1,$2,now()+interval '10 min')",
        user_id, label,
    )
    await pool.execute(
        "INSERT INTO jobs(job_type,payload) VALUES('password_reset_email',jsonb_build_object('token_hash',$1::text))",
        label,
    )


async def test_erasure_removes_only_authenticated_beta_account(client, db_pool, monkeypatch):
    enable_staging_erasure(monkeypatch)
    a, token, hdr = await signup(client, "erase-beta@test.com")
    b, _, other_hdr = await signup(client, "keep-beta@test.com")
    await seed_reset(db_pool, a, "test-a")
    await seed_reset(db_pool, b, "test-b")
    profile = {
        "has_sensitive_skin": True, "experience_level": "intermediate", "max_routine_steps": 10,
        "is_pregnant": False, "is_nursing": False, "allergies": ["test"], "avoid_ingredients": [], "skin_goals": [],
    }
    assert (await client.put("/profile", json=profile, headers=hdr)).status_code == 200
    policy = (await client.get("/consent", headers=hdr)).json()["required_policy_version"]
    assert (await client.post("/consent", json={"purpose": "test only", "policy_version": policy}, headers=hdr)).status_code == 200

    assert (await client.delete("/me")).status_code in {401, 403}
    assert (await client.delete("/me", headers=hdr)).status_code == 200
    for table in ("refresh_tokens", "password_reset_tokens", "consent_events", "user_profiles", "user_ingredient_constraints"):
        assert not await db_pool.fetchval(f"SELECT EXISTS(SELECT 1 FROM {table} WHERE user_id=$1)", a)
    assert not await db_pool.fetchval("SELECT EXISTS(SELECT 1 FROM users WHERE id=$1)", a)
    assert (await client.get("/me", headers=hdr)).status_code == 401
    assert (await client.post("/refresh", json={"refresh_token": token["refresh_token"]})).status_code == 401
    assert (await client.get("/me", headers=other_hdr)).status_code == 200
    assert await db_pool.fetchval("SELECT token_hash FROM password_reset_tokens WHERE user_id=$1", b) == "test-b"
    assert await db_pool.fetchval("SELECT count(*) FROM jobs WHERE payload->>'token_hash'='test-a'") == 0
    assert await db_pool.fetchval("SELECT count(*) FROM jobs WHERE payload->>'token_hash'='test-b'") == 1


async def test_erasure_rolls_back_if_unexpected_photo_records_exist(client, db_pool, monkeypatch):
    enable_staging_erasure(monkeypatch)
    subject, _, headers = await signup(client, "legacy-beta@test.com")
    await seed_reset(db_pool, subject, "keep-legacy")
    await db_pool.execute(
        "INSERT INTO analysis_usage(user_id,request_id,period_key) VALUES($1,'synthetic-legacy','2026-12')", subject
    )
    assert (await client.delete("/me", headers=headers)).status_code == 409
    assert (await client.get("/me", headers=headers)).status_code == 200
    assert await db_pool.fetchval("SELECT token_hash FROM password_reset_tokens WHERE user_id=$1", subject) == "keep-legacy"
    assert await db_pool.fetchval("SELECT count(*) FROM jobs WHERE payload->>'token_hash'='keep-legacy'") == 1


async def test_photo_or_billing_capable_environment_keeps_existing_behavior(client, db_pool, monkeypatch):
    enable_staging_erasure(monkeypatch)
    monkeypatch.setattr(settings, "async_image_storage_enabled", True)
    subject, _, headers = await signup(client, "skip-hard-delete@test.com")
    assert (await client.delete("/me", headers=headers)).status_code == 200
    assert await db_pool.fetchval("SELECT is_active FROM users WHERE id=$1", subject) is False


async def test_external_page_only_exposed_in_account_only_staging(client, monkeypatch):
    path = "/beta/account-deletion"
    assert (await client.get(path)).status_code == 404
    enable_staging_erasure(monkeypatch)
    page = await client.get(path)
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert 'fetch("/login"' in page.text and 'fetch("/me"' in page.text
    assert 'method="post"' in page.text and 'type="checkbox"' in page.text
    assert (await client.post(path)).status_code == 405
    monkeypatch.setattr(settings, "revenuecat_billing_enabled", True)
    assert (await client.get(path)).status_code == 404
