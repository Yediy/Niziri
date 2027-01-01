"""Configuration shared by the dormant Google synthetic data plane.

This profile is deliberately staging-only. It is not a provider agreement,
a launch switch, or consent to move real data.
"""
import ipaddress
import os
import re
from urllib.parse import parse_qs, urlsplit

_RFC1918 = tuple(ipaddress.ip_network(x) for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def _private_endpoint(raw, schemes, port):
    try:
        u = urlsplit(raw or "")
        ip = ipaddress.ip_address(u.hostname or "")
        if (u.scheme not in schemes or not any(ip in n for n in _RFC1918)
                or u.port != port or not u.password or u.fragment):
            raise ValueError
        return u
    except (TypeError, ValueError):
        raise ValueError("Google synthetic plane requires authenticated private IPv4 endpoints") from None


def validate_google_private(settings, *, api=False):
    if settings.storage_provider != "gcs":
        if settings.gcs_project or settings.gcs_bucket:
            raise ValueError("GCS configuration requires explicit gcs provider")
        return
    if settings.environment != "staging" or not settings.private_photo_beta:
        raise ValueError("Google storage is available only for the private synthetic staging profile")
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        raise ValueError("Google synthetic plane uses attached workload identity, not key files")
    project = settings.gcs_project or ""
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project) or settings.gcs_bucket != f"{project}-niziri-synthetic":
        raise ValueError("Google profile requires a project-specific synthetic-only bucket")
    if any(getattr(settings, k, None) for k in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key", "r2_bucket", "r2_endpoint")):
        raise ValueError("Google synthetic profile must not carry R2 configuration")
    db = _private_endpoint(settings.database_url, {"postgres", "postgresql"}, 5432)
    if db.username != "skincare_app" or db.path != "/niziri_synthetic" or parse_qs(db.query) != {
        "sslmode": ["verify-ca"], "sslrootcert": ["/secrets/sql-ca/ca.pem"]
    }:
        raise ValueError("Google synthetic plane requires verified-TLS restricted synthetic SQL runtime")
    if getattr(settings, "revenuecat_billing_enabled", False):
        raise ValueError("Google synthetic billing must remain disabled")
    if any(getattr(settings, k, None) for k in (
        "photo_erasure_database_url", "photo_erasure_journal_url", "photo_erasure_journal_key",
        "photo_erasure_journal_identity", "private_photo_erasure_intake_enabled",
        "revenuecat_billing_database_url", "revenuecat_api_key", "revenuecat_webhook_auth",
        "revenuecat_webhook_signing_secret", "catalog_admin_database_url", "catalog_admin_enabled"
    )):
        raise ValueError("Google synthetic plane excludes real billing, catalog writes and unverified erasure journal")
    if api:
        redis = _private_endpoint(settings.redis_url, {"rediss"}, 6378)
        if redis.path != "/1" or redis.username not in (None, "", "default") or parse_qs(redis.query) != {
            "ssl_cert_reqs": ["required"], "ssl_ca_certs": ["/secrets/redis-ca/ca.pem"]
        }:
            raise ValueError("Google synthetic plane requires verified-TLS Redis")
        if not settings.async_image_storage_enabled or settings.account_only_beta or settings.enable_docs or settings.allowed_origins:
            raise ValueError("Google synthetic API requires private gateway and no cross-origin clients")
        if settings.email_provider != "none" or settings.resend_api_key:
            raise ValueError("Google synthetic API must not send email")
        if len(settings.jwt_secret) < 32:
            raise ValueError("Google synthetic API requires an independent JWT secret")
