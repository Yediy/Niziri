"""AnalysisSubmissionService (Part V, Phase 23-24 of the production-
recommendation/async-analysis pass): the async counterpart to
app.domain.analysis_service.perform_analysis, but this one does not
run the CV pipeline itself -- it verifies consent, reserves quota,
creates/reuses the durable analysis_requests row, stores the raw image
in ephemeral object storage, and enqueues a job for a worker to pick
up. See ASYNC_ANALYSIS_ARCHITECTURE.md for the full sequence.

Deliberately gated by settings.async_image_storage_enabled (default
False): see CONSENT_ASYNC_PROCESSING_REVIEW.md for why. This service
refuses to enqueue at all while the flag is off, rather than silently
falling back to synchronous behavior -- a caller wanting synchronous
analysis today uses POST /analyze (app.domain.analysis_service)
directly, which this module does not touch or depend on.

mark_queued() and JobQueue.enqueue() are composed inside one explicit
transaction (Phase 24's "atomic DB enqueue") so a request can never be
left QUEUED with no corresponding job, or vice versa.

Failure-saga hardening (this pass): two failure windows this module's
own happy path did not previously cover, plus one concurrency gap.

  - create_request() failing after reserve_analysis() succeeded would
    leave the reservation stranded RESERVED forever (nothing else ever
    releases it, since the caller never gets an analysis_request to
    key a later release off of). Now wrapped: any exception here
    releases the reservation before propagating.
  - The random image reference commits before any object-storage PUT.
    An ambiguous PUT failure, cancellation, or enqueue failure cannot
    leave a newly written object without its database cleanup pointer.
    Only a confirmed deletion permits clearing that pointer.
  - Two truly concurrent first-time submissions for the same
    request_id: usage_repository.reserve()'s advisory-lock + UNIQUE
    (request_id) semantics correctly serialize them so only one gets a
    fresh RESERVED reservation, but the loser previously surfaced that
    as a bare AnalysisInProgressError instead of resolving to the same
    logical analysis, even though the winner is durably creating that
    exact row microseconds away. submit() now catches that specific
    case and polls get_request_by_request_id() (real, DB-uniqueness-
    backed state -- no process-local lock of any kind) for a bounded
    window before giving up and re-raising.

Server-side image input limits (Mobile Phase B post-merge audit repair
pass, section 7): the mobile client's own <=1600px-long-edge resize
(mobile/src/constants/capture.ts) is not a security boundary -- this
service independently rejects an oversized encoded/decoded payload or
an image whose header declares dimensions/pixel count beyond
MAX_ANALYSIS_IMAGE_LONG_EDGE/_PIXELS, using a cheap Pillow header read
(never a full pixel decompression) before the image is ever stored or
enqueued for the worker's own cv2.imdecode(). This is application-level
validation on top of, not a replacement for, a transport/edge
request-body size limit -- see DOKPLOY_DEPLOYMENT.md for the
production reverse-proxy requirement that rejects an oversized request
body before it ever reaches this process's own JSON parsing.
"""
import asyncio
import base64
import binascii
import io
import logging
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

import asyncpg
from PIL import Image as PILImage

from app.db import analysis_repository
from app.domain.entitlement import AnalysisInProgressError, UsagePolicyService
from app.observability import events as observability_events
from app.queue.base import JobQueue
from app.storage.ephemeral_image_store import EphemeralAnalysisImageStore

logger = logging.getLogger(__name__)

ANALYSIS_JOB_TYPE = "analysis"

# Bounded wait for a concurrent winner's create_request()+upload+enqueue
# sequence to become visible to a losing caller of the exact same
# request_id (see module docstring's third bullet). This is real
# Postgres round-trip time, not a fabricated SLA -- generous for even a
# slow local dev DB while still being a bounded, honest "give up and
# tell the truth" rather than a silent hang.
CONCURRENT_REPLAY_POLL_INTERVAL_SECONDS = 0.05
CONCURRENT_REPLAY_POLL_TIMEOUT_SECONDS = 5.0

# Server-side image input bounds (this pass's "the mobile client is
# not a security boundary" fix -- section 7 of the Mobile Phase B
# post-merge audit repair pass). The official mobile client resizes to
# a <=1600px long edge before submission (mobile/src/constants/
# capture.ts) -- these bounds intentionally leave tolerance above that
# so a legitimately-behaving client is never rejected, without ever
# trusting a client to have actually resized at all. Applied entirely
# independently of, and in addition to, that client-side resize (never
# a substitute for it, and never substituted BY it).
#
# Enforced in this exact order inside submit(), each one cheaper than
# the next: encoded-length (a string length check, no decoding) ->
# decoded-byte-count (after a strict base64 decode) -> image
# header/dimensions (Pillow, which reads only the header -- never a
# full pixel decompression, unlike the CV worker's own cv2.imdecode()
# later in the pipeline). This is a validation GATE in front of the
# existing single analysis pipeline, not a second pipeline or storage
# path of its own.
MAX_ANALYSIS_BASE64_CHARS = 4_000_000
MAX_ANALYSIS_DECODED_BYTES = 3_000_000
MAX_ANALYSIS_IMAGE_LONG_EDGE = 2048
MAX_ANALYSIS_IMAGE_PIXELS = 4_194_304
# Same formats as the first-party web picker. Mobile converts to JPEG.
# Passing these formats to Pillow restricts which parsers it invokes;
# an unsupported file is rejected before storage (including TIFF/GIF).
ANALYSIS_IMAGE_CONTENT_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


class AsyncImageStorageDisabledError(Exception):
    """Raised when settings.async_image_storage_enabled is False. The
    v2 HTTP layer maps this to 503 -- a deliberate, honest "this
    capability is not turned on yet", never a silent fallback to a
    different code path."""


class ConsentRequiredError(Exception):
    def __init__(self, required_policy_version: str):
        self.required_policy_version = required_policy_version
        super().__init__(f"Consent required for facial analysis (policy version {required_policy_version})")


class InvalidImageError(Exception):
    """Raised for a base64 payload that isn't valid base64 at all, that
    decodes to bytes no supported image format recognizes, or whose
    declared dimensions/pixel count exceed this module's own
    server-side bound (MAX_ANALYSIS_IMAGE_LONG_EDGE/_PIXELS) -- mirrors
    app.domain.analysis_service.InvalidImageError exactly, kept as a
    separate class so this module has no import-time dependency on the
    synchronous path. The v2 HTTP layer maps every case of this to 422.
    Never carries the underlying decoder/Pillow exception text -- only
    this class's own safe message ever reaches the client."""


class ImagePayloadTooLargeError(Exception):
    """Raised when the client's image payload (encoded or decoded)
    exceeds a deliberate server-side bound -- MAX_ANALYSIS_BASE64_CHARS
    or MAX_ANALYSIS_DECODED_BYTES. The mobile client's own resize is
    not a security boundary (section 7): this endpoint independently
    refuses an oversized payload regardless of what the client claims
    to have sent. The v2 HTTP layer maps this to 413."""


def _validate_image_header(image_bytes: bytes) -> str:
    """Bounded header/integrity check, not full pixel decompression.
    Restrict decoders to the documented still-image formats before
    opening untrusted content, disallow animation/multiple frames and
    return the detected media type for storage. Never surface underlying
    decoder exception text (which may include user data).
    """
    try:
        with PILImage.open(
            io.BytesIO(image_bytes), formats=list(ANALYSIS_IMAGE_CONTENT_TYPES)
        ) as img:
            width, height = img.size
            if not (0 < width <= MAX_ANALYSIS_IMAGE_LONG_EDGE
                    and 0 < height <= MAX_ANALYSIS_IMAGE_LONG_EDGE):
                raise InvalidImageError("image dimensions exceed the maximum allowed size")
            if width * height > MAX_ANALYSIS_IMAGE_PIXELS:
                raise InvalidImageError("image pixel count exceeds the maximum allowed size")
            if img.format not in ANALYSIS_IMAGE_CONTENT_TYPES or getattr(img, "n_frames", 1) != 1:
                raise InvalidImageError("only single-frame JPEG, PNG or WebP images are supported")
            content_type = ANALYSIS_IMAGE_CONTENT_TYPES[img.format]
            img.verify()
    except InvalidImageError:
        raise
    except Exception:
        raise InvalidImageError("image_base64 does not decode to a supported image") from None
    return content_type


@dataclass(frozen=True)
class SubmissionResult:
    analysis_request_id: UUID
    status: str
    # True if this call returned an already-existing analysis_request
    # for this exact request_id (Phase 23's idempotent-submit
    # requirement) rather than creating a fresh one -- no new
    # reservation, image, or job was created on a replay.
    replay: bool


class AnalysisSubmissionService:
    def __init__(
        self,
        pool: asyncpg.Pool,
        *,
        usage_policy_service: UsagePolicyService,
        image_store: EphemeralAnalysisImageStore,
        job_queue: JobQueue,
        async_image_storage_enabled: bool,
        required_policy_version: Optional[str] = None,
    ):
        self._pool = pool
        self._usage_policy_service = usage_policy_service
        self._image_store = image_store
        self._job_queue = job_queue
        self._async_image_storage_enabled = async_image_storage_enabled
        self._required_policy_version = required_policy_version

    async def submit(
        self,
        user_id: UUID,
        request_id: str,
        image_base64: str,
        *,
        region: str = "global",
        cell_id: Optional[str] = None,
    ) -> SubmissionResult:
        if not self._async_image_storage_enabled:
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="STORAGE_DISABLED",
            )
            raise AsyncImageStorageDisabledError()

        from app.db.consent_repository import REQUIRED_CONSENT_TYPE, REQUIRED_POLICY_VERSION, has_valid_consent

        version = self._required_policy_version or REQUIRED_POLICY_VERSION
        if not await has_valid_consent(self._pool, user_id, REQUIRED_CONSENT_TYPE, version):
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="CONSENT_REQUIRED",
            )
            raise ConsentRequiredError(version)

        # Idempotent submit (Phase 23): a retried POST with a
        # request_id that already has a durable analysis_requests row
        # returns that row's current state unchanged -- no second
        # reservation, image upload, or job.
        existing = await analysis_repository.get_request_by_request_id(self._pool, user_id, request_id)
        if existing is not None:
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="REPLAY",
            )
            return SubmissionResult(analysis_request_id=existing["id"], status=existing["status"], replay=True)

        # QuotaExceededError / AnalysisAlreadyCompletedError propagate
        # uncaught -- same contract as perform_analysis's synchronous
        # path, mapped to HTTP by the v2 route. AnalysisInProgressError
        # is handled specially: it means a truly concurrent submission
        # of this exact request_id is (or just was) creating the
        # durable row this call would otherwise return -- see
        # _await_concurrent_replay().
        try:
            reservation = await self._usage_policy_service.reserve_analysis(user_id, request_id)
        except AnalysisInProgressError as e:
            return await self._await_concurrent_replay(user_id, request_id, e)

        # Section 7A: reject an oversized encoded payload before ever
        # attempting to decode it -- a cheap string-length check, no
        # decoding work wasted on something we're going to refuse
        # anyway.
        if len(image_base64) > MAX_ANALYSIS_BASE64_CHARS:
            await self._usage_policy_service.release_reservation(user_id, reservation.id)
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="IMAGE_TOO_LARGE",
            )
            raise ImagePayloadTooLargeError("image_base64 exceeds the maximum allowed encoded size")

        # Strict base64 (`validate=True`): rejects any non-alphabet
        # character outright rather than silently discarding it (the
        # default's permissive behavior), so a corrupted/truncated/
        # wrong-encoding payload fails closed with an honest domain
        # error instead of decoding to unrelated garbage bytes. The
        # original decoder exception is never exposed to the client --
        # only this module's own InvalidImageError message is.
        try:
            image_bytes = base64.b64decode(image_base64, validate=True)
        except (binascii.Error, ValueError) as e:
            await self._usage_policy_service.release_reservation(user_id, reservation.id)
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="INVALID_IMAGE",
            )
            raise InvalidImageError("image_base64 is not valid base64") from e

        # Section 7B/7C: reject an oversized decoded payload, then
        # (only once we know it's small enough to be worth inspecting)
        # reject one whose header is unrecognized or whose declared
        # dimensions/pixel count exceed the deliberate server-side
        # bound -- both independent of, and never a substitute for,
        # the mobile client's own <=1600px-long-edge resize (section
        # 7D: the client is not a security boundary).
        if len(image_bytes) > MAX_ANALYSIS_DECODED_BYTES:
            await self._usage_policy_service.release_reservation(user_id, reservation.id)
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="IMAGE_TOO_LARGE",
            )
            raise ImagePayloadTooLargeError("decoded image exceeds the maximum allowed size")

        try:
            content_type = _validate_image_header(image_bytes)
        except InvalidImageError:
            await self._usage_policy_service.release_reservation(user_id, reservation.id)
            observability_events.analysis_submission(
                request_id=request_id, user_id=str(user_id), outcome="INVALID_IMAGE",
            )
            raise

        try:
            req = await analysis_repository.create_request(
                self._pool, user_id, request_id,
                usage_reservation_id=reservation.id, home_region=region, cell_id=cell_id,
            )
        except Exception:
            # Failure window A: create_request() never returned a row,
            # so there is no analysis_request to key a later release
            # off of -- release now, or this reservation is stranded
            # RESERVED forever.
            await self._usage_policy_service.release_reservation(user_id, reservation.id)
            observability_events.analysis_submission(request_id=request_id, user_id=str(user_id), outcome="ERROR")
            raise

        stored = self._image_store.reserve(region=region)
        try:
            # Pre-commit the random key before R2 sees any bytes. A
            # crash after PUT but before enqueue, or a lost PUT response,
            # still leaves a durable cleanup pointer.
            await analysis_repository.record_ephemeral_image_reference(
                self._pool, user_id, req["id"],
                image_object_key=stored.object_key, image_expires_at=stored.expires_at,
            )
            await self._image_store.put_reserved(stored, image_bytes, content_type=content_type)
        except Exception:
            # A failed response is not proof the object is absent. Keep
            # the pointer for the worker to retry at expiry instead of
            # clearing it after an immediate, potentially racing HEAD.
            await self._usage_policy_service.release_reservation(user_id, reservation.id)
            await analysis_repository.mark_failed(self._pool, user_id, req["id"], "IMAGE_STORAGE_UNAVAILABLE")
            observability_events.analysis_submission(request_id=request_id, user_id=str(user_id), outcome="ERROR")
            raise

        try:
            async with self._pool.acquire() as conn:
                async with conn.transaction():
                    await analysis_repository.mark_queued(
                        self._pool, user_id, req["id"],
                        image_object_key=stored.object_key, image_expires_at=stored.expires_at,
                        conn=conn,
                    )
                    await self._job_queue.enqueue(
                        ANALYSIS_JOB_TYPE,
                        {"analysis_request_id": str(req["id"]), "user_id": str(user_id)},
                        request_id=request_id,
                        conn=conn,
                    )
        except Exception:
            # Failure window B: the upload succeeded but the atomic
            # mark_queued()+enqueue() transaction did not commit -- see
            # module docstring's second bullet.
            await self._compensate_orphaned_upload(user_id, req["id"], reservation.id, stored)
            observability_events.analysis_submission(request_id=request_id, user_id=str(user_id), outcome="ERROR")
            raise

        observability_events.analysis_submission(request_id=request_id, user_id=str(user_id), outcome="QUEUED")
        return SubmissionResult(analysis_request_id=req["id"], status="QUEUED", replay=False)

    async def _compensate_orphaned_upload(
        self, user_id: UUID, analysis_request_id: UUID, reservation_id: UUID, stored,
    ) -> None:
        """Compensation for failure window B (see module docstring).
        Runs each of its three steps independently -- a failure in one
        (e.g. the DB being the very thing that's down) must not skip
        the others, and every one of them is itself best-effort against
        a system that just failed once already."""
        confirmed_deleted = False
        try:
            confirmed_deleted = await self._image_store.delete_if_confirmed(stored.object_key)
        except Exception:
            logger.warning(
                "analysis_submission: orphan-cleanup delete raised (analysis_request_id=%s)",
                analysis_request_id,
            )

        if confirmed_deleted:
            try:
                await analysis_repository.clear_image_reference(self._pool, analysis_request_id)
            except Exception:
                # Keeping a reference to already-absent storage is safe:
                # the expiry worker can retry and confirm absence.
                logger.warning("analysis_submission: confirmed orphan deletion; reference cleanup pending")
        else:
            logger.warning("analysis_submission: orphan deletion not confirmed; pre-recorded reference retained")

        try:
            await self._usage_policy_service.release_reservation(user_id, reservation_id)
        except Exception:
            logger.error(
                "analysis_submission: could not release usage reservation for analysis_request_id=%s",
                analysis_request_id,
            )

        try:
            await analysis_repository.mark_failed(self._pool, user_id, analysis_request_id, "ENQUEUE_FAILED")
        except Exception:
            logger.error(
                "analysis_submission: could not mark analysis_request_id=%s FAILED after enqueue failure",
                analysis_request_id,
            )

    async def _await_concurrent_replay(
        self, user_id: UUID, request_id: str, original_error: AnalysisInProgressError,
    ) -> "SubmissionResult":
        """A concurrent winner is (or was, microseconds ago) creating
        the durable analysis_requests row for this exact request_id --
        poll for it rather than surfacing a bare in-progress error to
        every losing caller. Backed entirely by real DB state
        (analysis_requests.request_id is UNIQUE) -- no process-local
        lock, no in-memory coordination; this works correctly across
        multiple worker/API processes for exactly that reason."""
        deadline = asyncio.get_event_loop().time() + CONCURRENT_REPLAY_POLL_TIMEOUT_SECONDS
        while True:
            existing = await analysis_repository.get_request_by_request_id(self._pool, user_id, request_id)
            if existing is not None:
                return SubmissionResult(analysis_request_id=existing["id"], status=existing["status"], replay=True)
            if asyncio.get_event_loop().time() >= deadline:
                # The winner's reservation exists but its
                # analysis_requests row still doesn't, after a generous
                # bounded wait -- something is stuck (not merely slow).
                # Honest failure, not an infinite wait: re-raise the
                # original, real error rather than fabricating a new one.
                raise original_error
            await asyncio.sleep(CONCURRENT_REPLAY_POLL_INTERVAL_SECONDS)
