"""Real HTTP, Postgres RLS and Redis coverage for the account-only signup gate."""

from uuid import UUID

import pytest

from app.config import settings


_VALID_POLICY = {
    "age_18_or_older": True,
    "accepted_terms_version": "2.0",
    "acknowledged_privacy_version": "2.0",
}
_CREDENTIALS = {
    "email": "policy-synthetic@example.com",
    "password": "synthetic-disposable-password",
}


@pytest.fixture
def require_policy(monkeypatch):
    monkeypatch.setattr(settings, "require_current_account_policy", True)
    monkeypatch.setattr(settings, "account_only_beta", True)
    monkeypatch.setattr(settings, "private_photo_beta", False)
    monkeypatch.setattr(settings, "async_image_storage_enabled", False)
    monkeypatch.setattr(settings, "revenuecat_billing_enabled", False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "policy",
    [
        {},
        {**_VALID_POLICY, "age_18_or_older": False},
        {**_VALID_POLICY, "age_18_or_older": "true"},
        {**_VALID_POLICY, "age_18_or_older": 1},
        {**_VALID_POLICY, "age_18_or_older": None},
        {**_VALID_POLICY, "accepted_terms_version": None},
        {**_VALID_POLICY, "acknowledged_privacy_version": None},
        {**_VALID_POLICY, "accepted_terms_version": "1.0"},
        {**_VALID_POLICY, "acknowledged_privacy_version": "1.0"},
        {**_VALID_POLICY, "accepted_terms_version": "2.0 "},
    ],
)
async def test_direct_signup_rejects_non_current_or_missing_attestation(client, db_pool, require_policy, policy):
    response = await client.post("/signup", json={**_CREDENTIALS, **policy})
    assert response.status_code == 422, response.text
    assert await db_pool.fetchval("SELECT count(*) FROM users WHERE email=$1", _CREDENTIALS["email"]) == 0


@pytest.mark.asyncio
async def test_direct_signup_persists_approved_policy_adult_attestation(client, db_pool, require_policy):
    response = await client.post("/signup", json={**_CREDENTIALS, **_VALID_POLICY})
    assert response.status_code == 200, response.text
    user_id = UUID(response.json()["id"])
    row = await db_pool.fetchrow(
        """SELECT accepted_terms_version, acknowledged_privacy_version, signup_acknowledged_at
           FROM users WHERE id=$1""",
        user_id,
    )
    assert row["accepted_terms_version"] == row["acknowledged_privacy_version"] == "2.0"
    assert row["signup_acknowledged_at"] is not None

    duplicate = await client.post("/signup", json={**_CREDENTIALS, **_VALID_POLICY})
    assert duplicate.status_code == 409, duplicate.text
    assert await db_pool.fetchval("SELECT count(*) FROM users WHERE email=$1", _CREDENTIALS["email"]) == 1
    assert await db_pool.fetchval("SELECT signup_acknowledged_at FROM users WHERE id=$1", user_id) == row["signup_acknowledged_at"]
    login = await client.post("/login", json=_CREDENTIALS)
    assert login.status_code == 200, login.text


@pytest.mark.asyncio
async def test_existing_legacy_account_stays_accessible_without_fabricated_attestation(client, db_pool, monkeypatch, require_policy):
    # One account legitimately signed up before the policy flag was enabled.
    monkeypatch.setattr(settings, "require_current_account_policy", False)
    signup = await client.post("/signup", json=_CREDENTIALS)
    assert signup.status_code == 200, signup.text
    user_id = UUID(signup.json()["id"])
    login = await client.post("/login", json=_CREDENTIALS)
    assert login.status_code == 200, login.text
    old_tokens = login.json()
    auth = {"Authorization": f"Bearer {old_tokens['access_token']}"}

    # Legacy consent is not adult account attestation and cannot unlock
    # image processing in the new account-only profile.
    old_consent = await client.post("/consent", headers=auth, json={
        "consent_type": "facial_analysis", "policy_version": "1.0",
        "purpose": "synthetic legacy consent",
    })
    assert old_consent.status_code == 200, old_consent.text
    assert (await client.get("/consent", headers=auth)).json()["has_valid_consent"]

    monkeypatch.setattr(settings, "require_current_account_policy", True)
    # Previously issued token, refresh, new login and profile still work,
    # not a silent lockout behind a new contract.
    assert (await client.get("/me", headers=auth)).status_code == 200
    refreshed = await client.post("/refresh", json={"refresh_token": old_tokens["refresh_token"]})
    assert refreshed.status_code == 200, refreshed.text
    assert (await client.post("/login", json=_CREDENTIALS)).status_code == 200
    auth = {"Authorization": f"Bearer {refreshed.json()['access_token']}"}
    assert (await client.get("/me", headers=auth)).status_code == 200
    assert (await client.get("/health/ready")).status_code == 200
    # Valid and stale consent alike cannot enable photo submission (even
    # unauthenticated malformed bodies must hit the fail-closed gate).
    for path in ("/analyze", "/api/v2/analyses"):
        response = await client.post(path, headers=auth, content=b"not JSON")
        assert response.status_code == 503, response.text
    row = await db_pool.fetchrow(
        """SELECT accepted_terms_version, acknowledged_privacy_version, signup_acknowledged_at
           FROM users WHERE id=$1""",
        user_id,
    )
    assert tuple(row) == (None, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/analyze", "/analyze/", "/api/v2/analyses", "/api/v2/analyses/"])
@pytest.mark.parametrize("account_only", [True, False])
async def test_policy_gate_refuses_both_image_paths_before_body_even_if_account_flag_drifts(
    client, require_policy, monkeypatch, path, account_only
):
    # Invalid settings are rejected at startup; this is additional
    # protection against an in-process config inconsistency.
    monkeypatch.setattr(settings, "account_only_beta", account_only)
    response = await client.post(path, content=b"not JSON", headers={"Content-Type": "application/json"})
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "Face scans are unavailable in this beta."}
