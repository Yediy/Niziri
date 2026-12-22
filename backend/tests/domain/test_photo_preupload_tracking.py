import base64
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image

from app.db import analysis_repository, consent_repository
from app.domain.analysis_submission_service import AnalysisSubmissionService, ConsentRequiredError
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["db-reference", "ambiguous-put"])
@pytest.mark.parametrize("image_format, media_type", [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")])
async def test_image_is_never_sent_without_committed_pointer(monkeypatch, failure, image_format, media_type):
    events = []
    user_id, request_row_id = uuid4(), uuid4()
    pointer = {}

    async def precommit(_pool, user, request, **reference):
        assert user == user_id and request == request_row_id
        if failure == "db-reference":
            raise RuntimeError(failure)
        pointer.update(reference)
        events.append("reference committed")

    async def put(key, image_bytes, *, content_type):
        assert pointer["image_object_key"] == key
        assert image_bytes and content_type == media_type
        events.append("put occurred")
        raise RuntimeError(failure)

    monkeypatch.setattr(consent_repository, "has_valid_consent", AsyncMock(return_value=True))
    monkeypatch.setattr(analysis_repository, "get_request_by_request_id", AsyncMock(return_value=None))
    monkeypatch.setattr(analysis_repository, "create_request", AsyncMock(return_value={"id": request_row_id}))
    monkeypatch.setattr(analysis_repository, "record_ephemeral_image_reference", precommit)
    clear = AsyncMock()
    monkeypatch.setattr(analysis_repository, "clear_image_reference", clear)
    failed = AsyncMock()
    monkeypatch.setattr(analysis_repository, "mark_failed", failed)
    object_store = SimpleNamespace(put=put, delete=AsyncMock())
    usage = SimpleNamespace(reserve_analysis=AsyncMock(return_value=SimpleNamespace(id=uuid4())), release_reservation=AsyncMock())
    service = AnalysisSubmissionService(
        object(), usage_policy_service=usage, image_store=EphemeralAnalysisImageStore(object_store),
        job_queue=SimpleNamespace(enqueue=AsyncMock()), async_image_storage_enabled=True,
        required_policy_version="2.0",
    )
    image = io.BytesIO()
    Image.new("RGB", (20,20), "white").save(image, format=image_format)
    with pytest.raises(RuntimeError, match=failure):
        await service.submit(user_id, str(uuid4()), base64.b64encode(image.getvalue()).decode())
    if failure == "db-reference":
        assert events == []
    else:
        assert events == ["reference committed", "put occurred"]
        assert pointer["image_expires_at"] is not None
    clear.assert_not_awaited()
    object_store.delete.assert_not_awaited()
    failed.assert_awaited_once()
    usage.release_reservation.assert_awaited_once()


@pytest.mark.asyncio
async def test_private_upload_rejects_account_that_only_granted_old_version(monkeypatch):
    async def only_old_grant(_pool, _uid, _type, version):
        return version == "1.0"

    monkeypatch.setattr(consent_repository, "has_valid_consent", only_old_grant)
    storage = SimpleNamespace(put=AsyncMock())
    service = AnalysisSubmissionService(
        object(), usage_policy_service=object(), image_store=EphemeralAnalysisImageStore(storage),
        job_queue=object(), async_image_storage_enabled=True, required_policy_version="2.0",
    )
    with pytest.raises(ConsentRequiredError) as blocked:
        await service.submit(uuid4(), str(uuid4()), "does not reach image decoding")
    assert blocked.value.required_policy_version == "2.0"
    storage.put.assert_not_awaited()
