import pytest

from app.config import settings


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path", ["/analyze", "/analyze/", "/api/v2/analyses", "/api/v2/analyses/"]
)
async def test_account_only_beta_rejects_image_submissions_before_parsing(
    path, client, monkeypatch
):
    monkeypatch.setattr(settings, "account_only_beta", True)
    response = await client.post(
        path, content=b"not JSON", headers={"content-type": "application/json"}
    )
    assert response.status_code == 503
    assert response.json() == {"detail": "Face scans are unavailable in this beta."}


@pytest.mark.asyncio
async def test_account_only_beta_keeps_readiness_available(client, monkeypatch):
    monkeypatch.setattr(settings, "account_only_beta", True)
    response = await client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
