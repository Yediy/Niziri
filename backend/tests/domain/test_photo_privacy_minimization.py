"""Regression coverage for the privacy surface, using only synthetic pixels."""
import base64
import io
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app.api.v2.analyses import AnalysisSubmitRequest, PhotoPayloadSafeRoute
from app.cv import pipeline
from app.cv.capture_assessment import QualityStatus
from app.db import analysis_repository, consent_repository
from app.domain.analysis_submission_service import (
    AnalysisSubmissionService, InvalidImageError, _validate_image_header,
)
from app.observability import events
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore


def _image(fmt, *, size=(24, 24), animated=False):
    buf = io.BytesIO()
    img = Image.new("RGB", size, "white")
    opts = ({"save_all": True, "append_images": [Image.new("RGB", size, "black")],
             "duration": 50, "loop": 0} if animated else {})
    img.save(buf, format=fmt, **opts)
    return buf.getvalue()


@pytest.mark.parametrize("fmt, media_type", [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")])
def test_supported_still_images(fmt, media_type):
    assert _validate_image_header(_image(fmt)) == media_type


@pytest.mark.parametrize("fmt, animated", [("TIFF", False), ("GIF", False), ("BMP", False),
                                            ("PNG", True), ("WEBP", True)])
def test_unsupported_and_animated_formats_are_rejected(fmt, animated):
    with pytest.raises(InvalidImageError):
        _validate_image_header(_image(fmt, animated=animated))


def test_dimensions_rejected_before_storage():
    with pytest.raises(InvalidImageError, match="dimensions"):
        _validate_image_header(_image("PNG", size=(2049, 16)))


@pytest.mark.asyncio
async def test_unsupported_format_releases_reservation_without_recording_or_uploading(monkeypatch):
    monkeypatch.setattr(consent_repository, "has_valid_consent", AsyncMock(return_value=True))
    monkeypatch.setattr(analysis_repository, "get_request_by_request_id", AsyncMock(return_value=None))
    create = AsyncMock()
    monkeypatch.setattr(analysis_repository, "create_request", create)
    obj = SimpleNamespace(put=AsyncMock())
    usage = SimpleNamespace(reserve_analysis=AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())),
                            release_reservation=AsyncMock())
    service = AnalysisSubmissionService(
        object(), usage_policy_service=usage, image_store=EphemeralAnalysisImageStore(obj),
        job_queue=object(), async_image_storage_enabled=True, required_policy_version="2.0",
    )
    with pytest.raises(InvalidImageError):
        await service.submit(uuid.uuid4(), str(uuid.uuid4()), base64.b64encode(_image("TIFF")).decode())
    create.assert_not_awaited()
    obj.put.assert_not_awaited()
    usage.release_reservation.assert_awaited_once()


def test_invalid_photo_body_is_not_echoed():
    from fastapi import APIRouter
    app = FastAPI()
    router = APIRouter(route_class=PhotoPayloadSafeRoute)

    @router.post("/photo")
    def submit(payload: AnalysisSubmitRequest):
        return {"ok": True}

    app.include_router(router)
    client = TestClient(app)
    sentinel = "private-payload-sentinel"
    for payload in [{"image_base64": sentinel}, {"image_base64": {"unexpected": sentinel}, "request_id": ""}]:
        result = client.post("/photo", json=payload)
        assert result.status_code == 422
        assert sentinel not in result.text
        assert "input" not in result.text


def test_capture_logs_do_not_contain_geometry_or_quality_values(monkeypatch):
    logged = []
    monkeypatch.setattr(pipeline.logger, "info", lambda message, *args: logged.append(message % args))
    instance = pipeline.FacialAnalysisPipeline.__new__(pipeline.FacialAnalysisPipeline)
    coords = np.array([[99., 88., 77.]])
    assessment = SimpleNamespace(quality_status=QualityStatus.PASS, overall_quality=0.98765,
                                 yaw=12.345, pitch=23.456, roll=34.567)
    instance._decode_image = lambda _: np.zeros((8, 8, 3))
    instance.landmark_extractor = SimpleNamespace(extract=lambda _: SimpleNamespace(landmarks=coords))
    instance.capture_assessor = SimpleNamespace(assess=lambda *_: assessment)
    instance.metric_extractor = SimpleNamespace(compute_all_metric_results=lambda *_: {"metric": "scalar"})
    result = instance.analyze(b"synthetic")
    assert logged == ["Analysis complete: status=PASS"]
    assert set(result) == {"metric_results", "capture_assessment", "eligible_for_longitudinal_comparison"}
    assert result["capture_assessment"] is assessment
    assert "landmarks" not in result
    err = pipeline.CaptureQualityFailedError(assessment)
    assert str(err) == "Capture quality failed"
    assert err.capture_assessment is assessment


def test_exif_failure_does_not_log_exception_value(monkeypatch):
    logged = []
    monkeypatch.setattr(pipeline.logger, "debug", lambda message, *args: logged.append(message % args))
    def broken(*args, **kwargs):
        raise ValueError("private EXIF sentinel")
    monkeypatch.setattr(Image, "open", broken)
    image = np.zeros((8, 8, 3))
    instance = pipeline.FacialAnalysisPipeline.__new__(pipeline.FacialAnalysisPipeline)
    assert instance._correct_orientation(b"synthetic", image) is image
    assert logged == ["EXIF orientation correction skipped"]


def test_submission_observability_accepts_only_canonical_request_uuid(monkeypatch):
    recorded = []
    monkeypatch.setattr(events, "_emit", lambda name, **fields: recorded.append(fields))
    request_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    events.analysis_submission(request_id=request_id, user_id=user_id, outcome="QUEUED")
    events.analysis_submission(request_id="private-payload-sentinel", user_id=user_id, outcome="INVALID_IMAGE")
    assert recorded[0]["request_id"] == request_id
    assert recorded[1]["request_id"] is None
