# Photo-data and diagnostic boundary: candidate review

**Private candidate only.** No change to deployment, production access,
photo-retention intervals, Pillow, consent version, or worker scheduling.
Do not treat this as proof of provider authorization or legal compliance.

## Data flow reviewed

- The web client sends a JPEG, PNG or WebP still photo as base64 authenticated
  JSON. Mobile resizes and saves JPEG before submission. The async API
  independently checks 4,000,000 encoded characters, 3,000,000 decoded bytes,
  maximum 2048-pixel edge, maximum 4,194,304 pixels, and a supported still-image
  header/integrity check. Only JPEG/PNG/WebP parsers are selected, no multi-frame
  files. This is not a guarantee of safe decoding or a Pillow security fix.
- The API precommits a random R2 object key and expiry before putting the photo
  bytes. The R2 media type now matches the detected file format. Raw admitted
  bytes (including any embedded photo metadata) are briefly present in request,
  worker memory and private R2 until terminal cleanup or expiry/retry. There
  is no raw-photo database column, public object URL or durable queue payload
  containing the photo. The queue uses server-generated analysis/user UUIDs.
  The independent expiry/recovery policy still applies.
- The FaceMesh landmark array, image pixels, bounding boxes, region masks and
  CV working objects are in memory during analysis. Pipeline output explicitly
  consists of computed metric results, a capture assessment and a comparison
  eligibility flag; no coordinates/face mesh array is returned. The scorer
  serializes scalar values, confidence/status and reasons, and the worker
  stores those, the capture assessment (including scalar yaw/pitch/roll,
  quality sub-scores, failure reasons and version), aggregate scores, routine
  plan/product recommendations and comparison eligibility in account-scoped
  PostgreSQL results. Face-derived *scalar* geometry metrics (e.g. symmetry)
  and profile/constraint values can remain personal or potentially sensitive
  data even though no photo or landmark array is retained there. Do not
  describe the results as anonymous, purely non-sensitive or identification-free
  in a way that promises a legal classification.
- The code path does not intentionally use face measurements for identity
  matching, advertising or model training. Database recovery copies also
  contain the intentionally retained derived results and references. Actual
  backup restore/replay, provider contract coverage, operating locations,
  data-rights and retention fulfillment remain independent launch gates.

## Diagnostic changes

- CV logs no longer include actual angles/quality values, and EXIF parsing
  errors use a static message rather than arbitrary exception details.
  Capture quality exceptions have a static message; structured assessment
  remains available to the account-owned client.
- Photo validation responses use static 422 details rather than FastAPI's
  default Pydantic error input echo, which may include the submitted body.
- Orphan-compensation logs no longer include raw object keys or chained
  exception tracebacks. Submission telemetry only accepts a canonical UUID
  for a logged client request ID. Job/analysis/user correlation UUIDs,
  operational timing, closed outcome codes and categorical quality/metric
  abstention/product-match events can remain in logs. These can be linkable
  and are not anonymous; restrict access and apply provider log retention
  and deletion obligations rather than assuming instant log erasure.
- Keep request body/header capture, debug SDK wire logging, session replay,
  and error-reporting attachments disabled in deployed telemetry/proxies.
  This audit verified the reviewed application call sites only, not cloud,
  OS, CDN, managed telemetry, or provider access/retention configurations.
  The legacy sync route is not authorized for private photo mode and must
  remain blocked in account-only mode.

Regression tests use synthetic still/animated images, malformed photo JSON,
log sentinels and upload-precommit mocks; they never upload customer data.
