"""Runtime configuration limited to image jobs; never bootstraps API settings."""
from urllib.parse import urlsplit
from typing import Literal

import asyncpg
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ImageWorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    environment: str = "development"
    database_url: str = Field(repr=False)
    storage_provider: Literal["r2", "gcs"] = "r2"
    gcs_project: str | None = None
    gcs_bucket: str | None = None
    r2_account_id: str | None = None
    r2_access_key_id: str | None = Field(default=None, repr=False)
    r2_secret_access_key: str | None = Field(default=None, repr=False)
    r2_bucket: str | None = None
    r2_endpoint: str | None = None
    private_photo_beta: bool = False
    photo_erasure_database_url: str | None = Field(default=None, repr=False)
    photo_erasure_journal_url: SecretStr | None = None
    photo_erasure_journal_key: SecretStr | None = None
    photo_erasure_journal_identity: str | None = None
    db_pool_min_size: int = Field(default=2, ge=1)
    db_pool_max_size: int = Field(default=10, ge=1)
    db_pool_connect_timeout_seconds: float = Field(default=10.0, gt=0, allow_inf_nan=False)
    db_pool_command_timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @model_validator(mode="after")
    def validate_worker_inputs(self):
        from app.storage.google_private import validate_google_private
        validate_google_private(self)
        from app.domain.photo_erasure_journal import validate_journal_settings
        journal_ready = validate_journal_settings(self)
        if self.photo_erasure_database_url and not journal_ready:
            raise ValueError("Photo erasure finalization requires the independent restore journal")
        if journal_ready and not self.private_photo_beta:
            raise ValueError("Restore journal is only supported in the private photo candidate")
        if self.photo_erasure_database_url is not None:
            if not self.private_photo_beta or self.environment != "staging" or self.r2_bucket != "niziri-analysis-staging-private":
                raise ValueError("Photo erasure worker requires the private staging profile")
            erase_db = urlsplit(self.photo_erasure_database_url)
            image_db = urlsplit(self.database_url)
            if (erase_db.scheme not in ("postgres", "postgresql")
                or not erase_db.username or erase_db.username == image_db.username
                or (erase_db.hostname, erase_db.port, erase_db.path)
                   != (image_db.hostname, image_db.port, image_db.path)):
                raise ValueError("Photo erasure requires a separate worker identity on the same staging DB")
        if self.db_pool_min_size > self.db_pool_max_size:
            raise ValueError("DB_POOL_MIN_SIZE cannot exceed DB_POOL_MAX_SIZE")
        database = urlsplit(self.database_url)
        if database.scheme not in ("postgres", "postgresql") or not database.hostname or database.path in ("", "/"):
            raise ValueError("DATABASE_URL must be an asyncpg PostgreSQL DSN with host and database")
        for field in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key", "r2_bucket"):
            value = getattr(self, field)
            if self.storage_provider == "r2" and (not value or not value.strip() or value != value.strip()):
                raise ValueError(f"{field.upper()} must not be blank or padded")
        if self.r2_endpoint is not None:
            endpoint = urlsplit(self.r2_endpoint)
            if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
                raise ValueError("R2_ENDPOINT must be an HTTP(S) endpoint without credentials or query/fragment")
        if self.is_production:
            if any(marker in self.database_url.lower() for marker in (
                "localhost", "127.0.0.1", "[::1]", "postgres:postgres@", "_dev_only",
            )):
                raise ValueError("Production DATABASE_URL contains a dev/CI-only marker")
            if self.r2_endpoint is not None and urlsplit(self.r2_endpoint).scheme != "https":
                raise ValueError("Production R2_ENDPOINT must use HTTPS")
            for field in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key", "r2_bucket", "r2_endpoint"):
                if any(marker in (getattr(self, field) or "").lower() for marker in (
                    "changeme", "your-", "placeholder", "example",
                )):
                    raise ValueError(f"{field.upper()} looks like a placeholder")
        return self

    async def open_pool(self, application_name: str) -> asyncpg.Pool:
        return await asyncpg.create_pool(
            dsn=self.database_url,
            min_size=self.db_pool_min_size,
            max_size=self.db_pool_max_size,
            timeout=self.db_pool_connect_timeout_seconds,
            command_timeout=self.db_pool_command_timeout_seconds,
            server_settings={"application_name": application_name},
        )


class AnalysisWorkerSettings(ImageWorkerSettings):
    # Quota mode is read-only here; no RevenueCat webhook/API secrets are
    # needed to read the already-materialized entitlement rows.
    revenuecat_billing_enabled: bool = False
    revenuecat_entitlement_id: str = "premium"
    revenuecat_free_tier_allowance: int = Field(default=3, ge=0)
    revenuecat_paid_tier_allowance: int = Field(default=100, ge=0)
