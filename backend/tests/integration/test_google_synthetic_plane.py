"""Real API, DB, Redis and worker, native GCS adapter with mocked transport.
No network storage calls or human photos: input is a generated geometric image.
"""
import base64
import io
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from pydantic import SecretStr

from app.config import settings
from app.cv.pipeline import FacialAnalysisPipeline
from app.domain.analysis_execution_service import AnalysisExecutionService
from app.domain.entitlement import FreeTierEntitlementService, UsagePolicyService
from app.domain.product_matching_service import ProductMatchingService
from app.domain.safety_engine import SafetyEngine
from app.ml.scorer import FacialScorer
from app.queue.postgres_queue import PostgresJobQueue
from app.services.plan_service import PlanService
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore
from app.storage.gcs import GoogleCloudObjectStorage
from app.workers.analysis_worker import run_synthetic_batch
from tests.conftest import APP_DATABASE_URL
from tests.integration.test_private_catalog_rescan import _account, GATE

@pytest.mark.asyncio
async def test_google_adapter_real_route_job_terminal_and_erasure(client, app_db_pool, monkeypatch):
    storage = pytest.importorskip("google.cloud.storage")
    from google.api_core.exceptions import NotFound
    import asyncio
    objects = {}
    class Blob:
        def __init__(self, key):
            self.key = key
        def upload_from_string(self, data, **kw):
            assert kw["if_generation_match"] == 0
            assert self.key.startswith("ephemeral-analysis/")
            assert self.key not in objects
            objects[self.key] = data
        def download_as_bytes(self, **kw):
            if self.key not in objects:
                raise NotFound("fixture")
            return objects[self.key]
        def delete(self, **kw):
            if self.key not in objects:
                raise NotFound("fixture")
            del objects[self.key]
        def exists(self, **kw):
            return self.key in objects
    class Bucket:
        def blob(self, key):
            return Blob(key)
    class FakeClient:
        def bucket(self, name):
            assert name == "synthetic-qa-niziri-synthetic"
            return Bucket()
    def client_factory(*, project):
        assert project == "synthetic-qa"
        return FakeClient()
    monkeypatch.setattr(storage, "Client", client_factory)
    monkeypatch.setattr(settings, "storage_provider", "gcs")
    monkeypatch.setattr(settings, "gcs_project", "synthetic-qa")
    monkeypatch.setattr(settings, "gcs_bucket", "synthetic-qa-niziri-synthetic")
    monkeypatch.setattr(settings, "private_photo_beta", True)
    monkeypatch.setattr(settings, "private_photo_gateway_token", SecretStr(GATE["X-Niziri-Private-Gateway"]))
    monkeypatch.setattr(settings, "async_image_storage_enabled", True)
    monkeypatch.setattr(settings, "database_url", APP_DATABASE_URL)
    monkeypatch.setattr(settings, "revenuecat_billing_enabled", False)
    # Verify the actual route factory chooses the GCS adapter; do not
    # monkeypatch analysis submission. The fake SDK alone intercepts I/O.
    owner = await _account(client, allergies=["fragrance"])
    other = await _account(client)
    image = Image.new("RGB", (512, 512), (45, 90, 160))
    draw = ImageDraw.Draw(image)
    draw.rectangle((40,40,400,250), fill=(180,220,60))
    draw.line((20,450,490,20), fill=(220,60,80), width=10)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    image_b64 = base64.b64encode(buffer.getvalue()).decode()
    response = await client.post("/api/v2/analyses", headers=owner, json={
        "request_id": str(uuid4()), "image_base64": image_b64})
    assert response.status_code == 202, response.text
    analysis_id = response.json()["analysis_id"]
    assert len(objects) == 1
    assert (await client.get(f"/api/v2/analyses/{analysis_id}", headers=other)).status_code == 404
    queue = PostgresJobQueue(app_db_pool)
    usage = UsagePolicyService(app_db_pool, FreeTierEntitlementService())
    engine = SafetyEngine()
    worker = AnalysisExecutionService(
        app_db_pool, pipeline=FacialAnalysisPipeline(), scorer=FacialScorer(),
        plan_service=PlanService(), usage_policy_service=usage,
        product_matching_service=ProductMatchingService(app_db_pool, engine),
        safety_engine=engine,
        image_store=EphemeralAnalysisImageStore(GoogleCloudObjectStorage(
            project="synthetic-qa", bucket="synthetic-qa-niziri-synthetic")),
        require_private_photo_consent=True, private_photo_dsn=APP_DATABASE_URL)
    try:
        await run_synthetic_batch(queue, worker, asyncio.Event())
    finally:
        worker.close()
    result = await client.get(f"/api/v2/analyses/{analysis_id}", headers=owner)
    assert result.status_code == 200
    # Abstract geometric image need not be analyzable. No raw bytes may
    # remain after either terminal outcome.
    assert result.json()["status"] in ("COMPLETED", "FAILED"), result.text
    assert objects == {}
    assert (await client.get(f"/api/v2/analyses/{analysis_id}", headers=other)).status_code == 404
