"""Exact older API release candidate: protect both legacy and async paths."""

import pytest
from app.config import settings


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/analyze", "/analyze/", "/api/v2/analyses", "/api/v2/analyses/"])
@pytest.mark.parametrize("environment,account_only,async_enabled", [
    ("production", False, False),
    ("production", False, True),  # cannot enable emergency production photos by config drift
    ("PrOdUcTiOn", False, True),
    ("staging", True, False),
    ("development", True, True),
])
async def test_photo_gate_refuses_upload_before_body(
    client, monkeypatch, path, environment, account_only, async_enabled
):
    monkeypatch.setattr(settings, "environment", environment)
    monkeypatch.setattr(settings, "account_only_beta", account_only)
    monkeypatch.setattr(settings, "async_image_storage_enabled", async_enabled)
    response = await client.post(path, content=b"not JSON", headers={"Content-Type": "application/json"})
    assert response.status_code == 503, response.text
    assert response.json() == {"detail": "Face scans are unavailable."}
    assert (await client.get("/health/ready")).status_code == 200


@pytest.mark.asyncio
async def test_production_gate_preserves_existing_account_signup_login_and_refresh(
    client, monkeypatch, db_pool
):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "async_image_storage_enabled", False)
    monkeypatch.setattr(settings, "revenuecat_billing_enabled", False)
    credentials = {"email": "emergency-gate@example.com", "password": "synthetic-disposable-password"}
    created = await client.post("/signup", json=credentials)
    assert created.status_code == 200, created.text
    login = await client.post("/login", json=credentials)
    assert login.status_code == 200, login.text
    access = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get("/me", headers=access)).status_code == 200
    assert (await client.post("/refresh", json={"refresh_token": login.json()["refresh_token"]})).status_code == 200
    assert (await client.post("/consent", headers=access, json={
        "consent_type": "facial_analysis", "policy_version": "1.0", "purpose": "synthetic test"
    })).status_code == 200
    for path in ("/analyze", "/api/v2/analyses"):
        assert (await client.post(path, headers=access, content=b"not JSON")).status_code == 503
    status = await client.get("/api/v2/billing/status", headers=access)
    # Refresh rotation does not revoke the previous access token.
    assert status.status_code == 200, status.text
    assert status.json()["billing_enabled"] is False
