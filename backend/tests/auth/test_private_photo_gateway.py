import base64
import os

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

TOKEN = "synthetic-gateway-token-only-for-testing"


@pytest.fixture
def private_app(monkeypatch):
    # Synthetic fallbacks allow running these tests with --noconftest
    # and without real providers; the requests never reach DB or Redis.
    for key, value in {
        "DATABASE_URL": "postgresql://qa:qa@127.0.0.1:1/qa",
        "REDIS_URL": "redis://127.0.0.1:1/0",
        "JWT_SECRET": "synthetic-unit-test-secret-at-least-32-bytes",
        "PASSWORD_RESET_EMAIL_DELIVERY_KEY": base64.urlsafe_b64encode(bytes(32)).decode(),
    }.items():
        if key not in os.environ:
            monkeypatch.setenv(key, value)
    from app.config import settings
    from app.main import app
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "private_photo_beta", True)
    monkeypatch.setattr(settings, "private_photo_gateway_token", SecretStr(TOKEN))
    return TestClient(app)


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/signup"),
    ("POST", "/login"),
    ("POST", "/consent"),
    ("POST", "/api/v2/analyses"),
    ("GET", "/api/v2/analyses"),
    ("GET", "/api/v2/analyses/00000000-0000-0000-0000-000000000000"),
])
def test_gateway_required_before_auth_and_body_processing(private_app, method, path):
    assert private_app.request(method, path, content=b"invalid-json").status_code == 404
    bad = {"X-Niziri-Private-Gateway": "not-the-proxy-token"}
    assert private_app.request(method, path, headers=bad, content=b"invalid-json").status_code == 404


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/analyze"),
    ("DELETE", "/me"),
])
def test_gateway_does_not_enable_legacy_photo_or_incomplete_deletion(private_app, method, path):
    headers = {"X-Niziri-Private-Gateway": TOKEN}
    assert private_app.request(method, path, headers=headers).status_code == 404


def test_gateway_access_does_not_replace_user_auth(private_app):
    headers = {"X-Niziri-Private-Gateway": TOKEN}
    r = private_app.get("/api/v2/analyses", headers=headers)
    assert r.status_code == 401


@pytest.mark.parametrize("patch", [
    {"environment": "production"},
    {"private_photo_gateway_token": None},
    {"private_photo_gateway_token": "short"},
    {"async_image_storage_enabled": False},
    {"revenuecat_billing_enabled": True},
    {"enable_docs": True},
    {"account_only_beta": True},
    {"r2_bucket": "wrong-bucket"},
])
def test_private_profile_rejects_unsafe_configuration(private_app, patch):
    from app.config import Settings

    opts = {
        "environment": "staging",
        "private_photo_beta": True,
        "private_photo_gateway_token": TOKEN,
        "async_image_storage_enabled": True,
        "revenuecat_billing_enabled": False,
        "enable_docs": False,
        "account_only_beta": False,
        "r2_bucket": "niziri-analysis-staging-private",
        "r2_account_id": "synthetic-account",
        "r2_access_key_id": "synthetic-access",
        "r2_secret_access_key": "synthetic-secret",
    }
    opts.update(patch)
    with pytest.raises(ValidationError):
        Settings(**opts)


def test_valid_private_profile_constructs(private_app):
    from app.config import Settings

    config = Settings(
        environment="staging",
        private_photo_beta=True,
        private_photo_gateway_token=TOKEN,
        async_image_storage_enabled=True,
        revenuecat_billing_enabled=False,
        enable_docs=False,
        account_only_beta=False,
        r2_bucket="niziri-analysis-staging-private",
        r2_account_id="synthetic-account",
        r2_access_key_id="synthetic-access",
        r2_secret_access_key="synthetic-secret",
    )
    assert config.private_photo_beta
