import asyncio
import builtins
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.workers.image_worker_settings import ImageWorkerSettings


ENV = {
    "ENVIRONMENT": "production",
    "DATABASE_URL": "postgresql://worker:synthetic-test-credential@isolated.internal/niziri_test",
    "R2_ACCOUNT_ID": "synthetic-account",
    "R2_ACCESS_KEY_ID": "synthetic-access",
    "R2_SECRET_ACCESS_KEY": "synthetic-secret",
    "R2_BUCKET": "synthetic-bucket",
    "R2_ENDPOINT": "https://storage.qa.invalid",
}


@pytest.fixture
def isolated_worker(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # Never inherit credentials from a local .env.
    for key in ("JWT_SECRET", "REDIS_URL", "EMAIL_PROVIDER", "RESEND_API_KEY",
                "PASSWORD_RESET_FROM_EMAIL", "PASSWORD_RESET_URL_BASE",
                "PASSWORD_RESET_EMAIL_DELIVERY_KEY"):
        monkeypatch.delenv(key, raising=False)
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("REVENUECAT_BILLING_ENABLED", "false")
    original_import = builtins.__import__

    def forbid_api_settings(name, *args, **kwargs):
        if name == "app.config":
            raise AssertionError("Image workers must never load API settings")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", forbid_api_settings)


@pytest.mark.parametrize("key,value", [
    ("DATABASE_URL", ""),
    ("DATABASE_URL", "postgresql://postgres:postgres@isolated.internal/testdb"),
    ("R2_SECRET_ACCESS_KEY", ""),
    ("R2_ENDPOINT", "http://storage.qa.invalid"),
])
def test_config_fails_closed(isolated_worker, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError):
        ImageWorkerSettings()


@pytest.mark.parametrize("worker", ["analysis", "cleanup"])
def test_worker_entrypoint_needs_no_api_or_reset_secrets(isolated_worker, monkeypatch, worker):
    import asyncpg
    from app.storage import r2

    pool = SimpleNamespace(close=AsyncMock())
    connect = AsyncMock(return_value=pool)
    monkeypatch.setattr(asyncpg, "create_pool", connect)

    def client(name, **kwargs):
        assert name == "s3"
        assert kwargs["endpoint_url"] == ENV["R2_ENDPOINT"]
        return object()

    monkeypatch.setattr(r2.boto3, "client", client)

    if worker == "analysis":
        from app.workers import analysis_worker as entrypoint

        work = AsyncMock()
        monkeypatch.setattr(entrypoint, "_install_graceful_shutdown", lambda event: None)
        monkeypatch.setattr(entrypoint, "run_forever", work)
        name = "niziri-analysis-worker"
    else:
        from app.workers import image_cleanup as entrypoint

        work = AsyncMock(return_value=entrypoint.CleanupSweepResult())
        monkeypatch.setattr(entrypoint, "run_cleanup_sweep", work)
        name = "niziri-image-cleanup"

    asyncio.run(entrypoint._main())
    assert connect.await_args.kwargs["server_settings"] == {"application_name": name}
    assert connect.await_args.kwargs["dsn"] == ENV["DATABASE_URL"]
    work.assert_awaited_once()
    pool.close.assert_awaited_once()
