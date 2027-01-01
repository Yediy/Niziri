import asyncio
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from app.config import Settings
from app.storage.google_private import validate_google_private
from app.workers.image_worker_settings import AnalysisWorkerSettings
from app.storage.base import ObjectStorageUnavailableError, ObjectNotFoundError
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore
from app.storage.gcs import GoogleCloudObjectStorage

DB = "postgresql://skincare_app:fake-synthetic-secret@10.10.1.2:5432/niziri_synthetic?sslmode=verify-ca&sslrootcert=/secrets/sql-ca/ca.pem"
REDIS = "rediss://:fake-synthetic-secret@10.10.1.3:6378/1?ssl_cert_reqs=required&ssl_ca_certs=/secrets/redis-ca/ca.pem"
WORKER = dict(environment="staging", private_photo_beta=True, storage_provider="gcs",
              gcs_project="synthetic-qa", gcs_bucket="synthetic-qa-niziri-synthetic", database_url=DB)
API = dict(**WORKER, redis_url=REDIS, jwt_secret="synthetic" * 5, async_image_storage_enabled=True,
           enable_docs=False, allowed_origins=[], private_photo_gateway_token="synthetic-private-gateway-token-0123456789",
           email_provider="none", password_reset_email_delivery_key="unit-test-only-delivery-key-0123456789")

def test_gcp_explicit_staging_profile():
    assert Settings(_env_file=None, **API).storage_provider == "gcs"
    assert AnalysisWorkerSettings(_env_file=None, **WORKER).storage_provider == "gcs"

@pytest.mark.parametrize("patch", [
    {"environment": "production"}, {"private_photo_beta": False}, {"gcs_bucket": "other-bucket"},
    {"database_url": DB.replace("10.10.1.2", "railway.internal")}, {"database_url": DB.replace("verify-ca", "disable")},
    {"database_url": DB.replace("skincare_app", "postgres")}, {"database_url": DB.replace("niziri_synthetic", "skincare")},
    {"r2_account_id": "synthetic"}, {"revenuecat_billing_enabled": True},
])
def test_worker_and_api_fail_closed(patch):
    with pytest.raises(ValueError):
        AnalysisWorkerSettings(_env_file=None, **(WORKER | patch))
    with pytest.raises(ValueError):
        Settings(_env_file=None, **(API | patch))

@pytest.mark.parametrize("patch", [
    {"redis_url": REDIS.replace("rediss://", "redis://")}, {"redis_url": REDIS.replace("required", "none")},
    {"allowed_origins": ["*"]}, {"enable_docs": True}, {"async_image_storage_enabled": False},
    {"email_provider": "resend"}, {"storage_provider": "r2"}, {"private_photo_erasure_intake_enabled": True},
])
def test_api_private_transport_and_provider_rejection(patch):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **(API | patch))

@pytest.mark.asyncio
async def test_ephemeral_adapter_lifecycle_and_no_presigned_urls():
    pytest.importorskip("google.cloud.storage")
    from google.api_core.exceptions import NotFound, ServiceUnavailable
    client = Mock()
    blob = client.bucket.return_value.blob.return_value
    blob.download_as_bytes.return_value = b"fake-image"
    blob.exists.return_value = True
    adapter = GoogleCloudObjectStorage(project="synthetic-qa", bucket="synthetic-qa-niziri-synthetic", client=client)
    store = EphemeralAnalysisImageStore(adapter)
    reserved = store.reserve()
    await store.put_reserved(reserved, b"fake-image")
    blob.upload_from_string.assert_called_once()
    assert blob.upload_from_string.call_args.kwargs["if_generation_match"] == 0
    assert await store.retrieve(reserved.object_key) == b"fake-image"
    assert await adapter.exists(reserved.object_key)
    for f in (adapter.create_upload_authorization, adapter.create_download_authorization):
        with pytest.raises(ObjectStorageUnavailableError):
            await f(reserved.object_key)
    assert await store.delete_if_confirmed(reserved.object_key)
    blob.delete.side_effect = NotFound("sensitive raw provider message")
    assert await store.delete_if_confirmed(reserved.object_key)
    blob.delete.side_effect = ServiceUnavailable("sensitive raw provider message")
    assert not await store.delete_if_confirmed(reserved.object_key)
    blob.download_as_bytes.side_effect = NotFound("sensitive raw provider message")
    with pytest.raises(ObjectNotFoundError, match="ephemeral object not found"):
        await adapter.get(reserved.object_key)
    blob.exists.side_effect = NotFound("not found")
    assert not await adapter.exists(reserved.object_key)
    with pytest.raises(ObjectStorageUnavailableError):
        await adapter.put("private-other-object", b"x")

def test_gcs_sdk_is_not_imported_for_config():
    # A provider config can be validated with no SDK or credentials.
    validate_google_private(SimpleNamespace(**WORKER))

@pytest.mark.asyncio
async def test_synthetic_worker_batch_is_bounded(monkeypatch):
    from unittest.mock import AsyncMock
    from app.workers import analysis_worker
    claim = AsyncMock(return_value=True)
    monkeypatch.setattr(analysis_worker, "run_one_cycle", claim)
    await analysis_worker.run_synthetic_batch(object(), object(), asyncio.Event())
    assert claim.await_count == 8
    claim.reset_mock()
    claim.side_effect = [True, False]
    await analysis_worker.run_synthetic_batch(object(), object(), asyncio.Event())
    assert claim.await_count == 2
