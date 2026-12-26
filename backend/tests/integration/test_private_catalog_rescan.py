"""Private v2.0 HTTP -> queue -> real CV worker -> persisted result tests.

Only object storage is replaced with a local-memory fake. All accounts and
the synthetic catalog are disposable. The Wave 1B case uses the *committed*
Sept 18 evidence pack on an isolated database; it is not a fresh validation
of retailer availability, formulations, or clinical suitability.
"""
import base64
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.api.v2 import analyses as routes
from app.config import Settings, settings
from app.db import catalog_admin_repository
from app.domain.analysis_execution_service import AnalysisExecutionService
from app.domain.analysis_submission_service import AnalysisSubmissionService
from app.domain.catalog_wave1b_population import populate_wave1b
from app.domain.entitlement import FreeTierEntitlementService, UsagePolicyService
from app.domain.product_matching_service import ProductMatchingService
from app.queue.postgres_queue import PostgresJobQueue
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore
from app.workers.analysis_worker import run_one_cycle
from tests.api.test_analyses_v2 import FakeObjectStorage
from tests.conftest import APP_DATABASE_URL

PHOTO = Path(__file__).resolve().parents[1] / "fixtures/grace_hopper.jpg"
PACK = Path(__file__).resolve().parents[3] / "catalog_data/production/wave1b"
GATE = {"X-Niziri-Private-Gateway": "synthetic-catalog-qa-only-gateway-token"}


@pytest.fixture
async def private_flow(monkeypatch, app_db_pool):
    from app.cv.pipeline import FacialAnalysisPipeline
    from app.domain.safety_engine import SafetyEngine
    from app.ml.scorer import FacialScorer
    from app.services.plan_service import PlanService

    monkeypatch.setattr(settings, "private_photo_beta", True)
    monkeypatch.setattr(settings, "private_photo_gateway_token", SecretStr(GATE["X-Niziri-Private-Gateway"]))
    monkeypatch.setattr(settings, "async_image_storage_enabled", True)
    monkeypatch.setattr(settings, "database_url", APP_DATABASE_URL)
    storage = FakeObjectStorage()
    images = EphemeralAnalysisImageStore(storage)
    queue = PostgresJobQueue(app_db_pool)
    usage = UsagePolicyService(app_db_pool, FreeTierEntitlementService())
    monkeypatch.setattr(routes, "_build_submission_service", lambda: AnalysisSubmissionService(
        app_db_pool, usage_policy_service=usage, image_store=images,
        job_queue=queue, async_image_storage_enabled=True, required_policy_version="2.0",
    ))
    engine = SafetyEngine()
    worker = AnalysisExecutionService(
        app_db_pool, pipeline=FacialAnalysisPipeline(), scorer=FacialScorer(),
        plan_service=PlanService(), usage_policy_service=usage,
        product_matching_service=ProductMatchingService(app_db_pool, engine),
        safety_engine=engine, image_store=images, require_private_photo_consent=True,
        private_photo_dsn=APP_DATABASE_URL,
    )
    try:
        yield queue, worker, storage
    finally:
        worker.close()


async def _account(client, *, allergies=()):
    credential = {"email": f"catalog-qa-{uuid4().hex}@example.com",
                  "password": "synthetic-private-recommendation-test"}
    response = await client.post("/signup", headers=GATE, json={
        **credential, "age_18_or_older": True, "accepted_terms_version": "2.0",
        "acknowledged_privacy_version": "2.0",
    })
    assert response.status_code == 200, response.text
    response = await client.post("/login", headers=GATE, json=credential)
    assert response.status_code == 200, response.text
    headers = {**GATE, "Authorization": f"Bearer {response.json()['access_token']}"}
    response = await client.post("/consent", headers=headers, json={
        "policy_version": "2.0", "purpose": "synthetic QA", "age_18_or_older": True,
    })
    assert response.status_code == 200, response.text
    response = await client.put("/profile", headers=headers, json={
        "has_sensitive_skin": False, "experience_level": "intermediate",
        "max_routine_steps": 10, "is_pregnant": False, "is_nursing": False,
        "allergies": list(allergies), "avoid_ingredients": [],
    })
    assert response.status_code == 200, response.text
    return headers


async def _scan(client, headers, flow):
    queue, worker, storage = flow
    response = await client.post("/api/v2/analyses", headers=headers, json={
        "request_id": str(uuid4()), "image_base64": base64.b64encode(PHOTO.read_bytes()).decode(),
    })
    assert response.status_code == 202, response.text
    scan_id = response.json()["analysis_id"]
    assert await run_one_cycle(queue, worker)
    assert not storage.objects, "Terminal success must remove the raw upload"
    response = await client.get(f"/api/v2/analyses/{scan_id}", headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "COMPLETED", result
    assert result["result"]["eligible_for_longitudinal_comparison"] == (
        result["result"]["capture_assessment"]["quality_status"] == "PASS"
    )
    assert result["metric_results"]
    assert all(m["value"] is None for m in result["metric_results"] if m["status"] == "ABSTAINED")
    assert result["result"]["plan"]["metadata"]["routine_safety_decision"]["status"] != "UNSAFE"
    return result


def _plan_matches(scan):
    plan = scan["result"]["plan"]
    return [rec for step in plan["am_routine"] + plan["pm_routine"]
            for rec in step["product_recommendations"]]


async def test_private_async_catalog_allergy_and_rescan_history(
    client, db_pool, private_flow, synthetic_catalog, monkeypatch
):
    monkeypatch.setattr(settings, "catalog_market_or_region", "global")
    headers = await _account(client, allergies=["fragrance"])
    first = await _scan(client, headers, private_flow)
    second = await _scan(client, headers, private_flow)
    for scan in (first, second):
        matches = _plan_matches(scan)
        assert matches
        ids = {r["formulation_id"] for r in matches}
        assert str(synthetic_catalog["formulations"]["moisturizer"]) in ids
        assert str(synthetic_catalog["formulations"]["fragrance"]) not in ids
        assert all(r["safety_status"] in {"SAFE", "RESTRICTED"} for r in matches)
        for persisted in scan["product_recommendations"]:
            assert persisted["formulation_id"] in ids
            assert persisted["rules_version"]
            assert persisted["verification_date"]
    assert first["analysis_id"] != second["analysis_id"]
    response = await client.get("/api/v2/analyses", headers=headers, params={"limit": 1})
    assert response.status_code == 200, response.text
    page = response.json()
    assert [i["analysis_id"] for i in page["items"]] == [second["analysis_id"]]
    response = await client.get("/api/v2/analyses", headers=headers, params={"limit": 1, "cursor": page["next_cursor"]})
    assert response.status_code == 200, response.text
    assert [i["analysis_id"] for i in response.json()["items"]] == [first["analysis_id"]]
    assert response.json()["next_cursor"] is None
    assert (await client.get(f"/api/v2/analyses/{first['analysis_id']}", headers=headers)).json() == first
    other = await _account(client)
    assert (await client.get("/api/v2/analyses", headers=other)).json()["items"] == []
    assert (await client.get(f"/api/v2/analyses/{first['analysis_id']}", headers=other)).status_code == 404


async def test_private_async_committed_pack_requires_explicit_market(
    client, db_pool, catalog_admin_db_pool, clean_catalog_ingestion, private_flow, monkeypatch
):
    source = await catalog_admin_repository.create_source(
        catalog_admin_db_pool, name="Wave 1B Manufacturer Acquisition", source_type="curated_dataset"
    )
    report = await populate_wave1b(
        catalog_admin_db_pool, source_id=source["id"],
        manifest_bytes=(PACK / "manifest.jsonl").read_bytes(),
        dictionary_path=PACK / "ingredient_dictionary.json", actor="disposable-qa",
    )
    assert report.records_published == 11
    assert await db_pool.fetchval("SELECT count(*) FROM product_formulations WHERE market_or_region='us' AND publication_status='PUBLISHED'") == 11

    headers = await _account(client)
    monkeypatch.setattr(settings, "catalog_market_or_region", "global")
    first = await _scan(client, headers, private_flow)
    assert _plan_matches(first) == []
    assert first["product_recommendations"] == []

    monkeypatch.setattr(settings, "catalog_market_or_region", "us")
    second = await _scan(client, headers, private_flow)
    matches = _plan_matches(second)
    assert matches, "US-scoped worker must discover explicitly published US formulations"
    assert all(r["market_or_region"] == "us" for r in matches)
    published = {str(r["id"]) for r in await db_pool.fetch("SELECT id FROM product_formulations WHERE market_or_region='us' AND publication_status='PUBLISHED'")}
    assert {r["formulation_id"] for r in matches} <= published
    assert second["product_recommendations"]
    assert first["analysis_id"] != second["analysis_id"]
    assert (await client.get(f"/api/v2/analyses/{first['analysis_id']}", headers=headers)).json() == first


def test_catalog_market_is_explicit_and_closed_by_default(monkeypatch):
    monkeypatch.delenv("CATALOG_MARKET_OR_REGION", raising=False)
    assert Settings(_env_file=None).catalog_market_or_region == "global"
    monkeypatch.setenv("CATALOG_MARKET_OR_REGION", "us")
    assert Settings(_env_file=None).catalog_market_or_region == "us"
    monkeypatch.setenv("CATALOG_MARKET_OR_REGION", "us-east")
    with pytest.raises(ValueError):
        Settings(_env_file=None)
