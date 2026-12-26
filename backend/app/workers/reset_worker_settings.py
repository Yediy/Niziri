"""Minimal runtime boundary: reset email jobs do not require API/JWT, Redis,
image-storage or billing credentials. Never load API settings in this worker.
"""
from typing import Literal
from urllib.parse import urlsplit

import asyncpg
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ResetWorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    environment: Literal["development", "staging", "production"] = "development"
    account_only_beta: bool = False
    database_url: str = Field(repr=False)
    email_provider: Literal["none", "resend"] = "none"
    resend_api_key: str | None = Field(default=None, repr=False)
    password_reset_from_email: str | None = None
    password_reset_url_base: str = "skincare://reset-password"
    password_reset_email_delivery_key: str = Field(repr=False, min_length=32)
    db_pool_min_size: int = Field(default=1, ge=1)
    db_pool_max_size: int = Field(default=4, ge=1)
    db_pool_connect_timeout_seconds: float = Field(default=10.0, gt=0, allow_inf_nan=False)
    db_pool_command_timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_reset_inputs(self):
        db = urlsplit(self.database_url)
        if db.scheme not in ("postgres", "postgresql") or not db.hostname or db.path in ("", "/"):
            raise ValueError("DATABASE_URL must name a PostgreSQL host and database")
        if self.db_pool_min_size > self.db_pool_max_size:
            raise ValueError("DB_POOL_MIN_SIZE cannot exceed DB_POOL_MAX_SIZE")
        if not self.password_reset_email_delivery_key.strip() or self.password_reset_email_delivery_key != self.password_reset_email_delivery_key.strip():
            raise ValueError("PASSWORD_RESET_EMAIL_DELIVERY_KEY cannot be blank or padded")

        if self.environment == "production":
            if self.account_only_beta:
                raise ValueError("Production reset worker cannot use staging email restrictions")
            if any(marker in self.database_url.lower() for marker in (
                "localhost", "127.0.0.1", "[::1]", "postgres:postgres@", "_dev_only",
            )):
                raise ValueError("Production DATABASE_URL contains a dev/CI-only marker")
            if any(marker in self.password_reset_email_delivery_key.lower() for marker in (
                "test-only", "ci-only", "changeme", "placeholder",
            )):
                raise ValueError("Production PASSWORD_RESET_EMAIL_DELIVERY_KEY looks like a placeholder")
            if self.email_provider != "resend":
                raise ValueError("Production EMAIL_PROVIDER must be resend")

        if self.email_provider == "resend":
            for key, value in (
                ("RESEND_API_KEY", self.resend_api_key),
                ("PASSWORD_RESET_FROM_EMAIL", self.password_reset_from_email),
            ):
                if not value or value.strip().lower() in {"changeme", "change-me", "secret", "placeholder"} or value != value.strip():
                    raise ValueError(f"{key} must be configured")
            if "@" not in self.password_reset_from_email:
                raise ValueError("PASSWORD_RESET_FROM_EMAIL must identify a sender")
            url = urlsplit(self.password_reset_url_base)
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or url.password is not None or url.query or url.fragment
                    or url.path in ("", "/") or url.port not in (None, 443)):
                raise ValueError("PASSWORD_RESET_URL_BASE must be a clean HTTPS reset page URL")
            if self.environment == "production" and (
                url.hostname in {"localhost", "127.0.0.1", "::1", "example.com"}
                or url.hostname.endswith((".invalid", ".test", ".localhost", ".up.railway.app"))
            ):
                raise ValueError("Production PASSWORD_RESET_URL_BASE must use the real public reset website")
            if self.environment == "staging" or self.account_only_beta:
                if not (url.hostname.startswith("beta-web-") and url.hostname.endswith(".up.railway.app")
                        and url.path == "/reset-password" and url.port is None):
                    raise ValueError("Staging reset worker requires its established private beta reset page")
        return self

    async def open_pool(self) -> asyncpg.Pool:
        return await asyncpg.create_pool(
            dsn=self.database_url,
            min_size=self.db_pool_min_size,
            max_size=self.db_pool_max_size,
            timeout=self.db_pool_connect_timeout_seconds,
            command_timeout=self.db_pool_command_timeout_seconds,
            server_settings={"application_name": "niziri-password-reset-worker"},
        )
