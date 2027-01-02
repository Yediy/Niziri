from unittest.mock import AsyncMock

import pytest
from fastapi.routing import APIRoute

from tests.auth.test_private_photo_gateway import TOKEN, private_app


def _override_route_gate(client, path, method, monkeypatch):
    route = next(r for r in client.app.routes if isinstance(r, APIRoute) and r.path == path and method in r.methods)
    gate = route.dependant.dependencies[-1].call
    monkeypatch.setitem(client.app.dependency_overrides, gate, lambda: "a1a6e41f-b5e7-49da-8d4e-39aca0f0098e")


@pytest.mark.parametrize("attestation", [None, False, "true"])
def test_private_signup_rejects_missing_false_or_coerced_age(private_app, monkeypatch, attestation):
    _override_route_gate(private_app, "/signup", "POST", monkeypatch)
    payload = {"email": "qa@example.com", "password": "synthetic-test-credential"}
    if attestation is not None:
        payload["age_18_or_older"] = attestation
    response = private_app.post("/signup", headers={"X-Niziri-Private-Gateway": TOKEN}, json=payload)
    assert response.status_code == 422


@pytest.mark.parametrize(("version", "attestation", "status"), [("1.0", True, 409), ("2.0", False, 422), ("2.0", True, 200)])
def test_private_policy_requires_current_version_and_adult_attestation(private_app, monkeypatch, version, attestation, status):
    from app.db import connection, consent_repository

    _override_route_gate(private_app, "/consent", "POST", monkeypatch)
    monkeypatch.setattr(connection, "get_db_pool", lambda: object())
    record = AsyncMock(return_value={"policy_version": version})
    monkeypatch.setattr(consent_repository, "record_consent", record)
    response = private_app.post("/consent", headers={"X-Niziri-Private-Gateway": TOKEN}, json={
        "policy_version": version, "purpose": "facial skin analysis", "age_18_or_older": attestation,
    })
    assert response.status_code == status
    assert record.await_count == int(status == 200)


@pytest.mark.parametrize(("private", "version"), [(True, "2.0"), (False, "1.0")])
def test_consent_status_version_is_scoped_to_private_profile(private_app, monkeypatch, private, version):
    from app.config import settings
    from app.db import connection, consent_repository

    _override_route_gate(private_app, "/consent", "GET", monkeypatch)
    monkeypatch.setattr(settings, "private_photo_beta", private)
    monkeypatch.setattr(connection, "get_db_pool", lambda: object())
    has_consent = AsyncMock(return_value=False)
    monkeypatch.setattr(consent_repository, "has_valid_consent", has_consent)
    result = private_app.get("/consent", headers={"X-Niziri-Private-Gateway": TOKEN})
    assert result.status_code == 200
    assert result.json()["required_policy_version"] == version
    assert has_consent.await_args.args[-1] == version
