# Private photo-analysis QA (not a public beta)

Branch profile only. Do not enable in production or the existing account beta.
Run with a dedicated test Postgres database/role, dedicated Redis, and scoped R2
credentials for `niziri-analysis-staging-private`; do not reference production
or existing testers' infrastructure. Use synthetic test photos and disposable
accounts until actual consent/retention and account erasure are approved.

- API: leave public networking disabled. Use Railway private DNS from a
  same-origin gateway that serves the UI and proxies requests to this API.
  Require an identity-aware access allowlist on **all** gateway routes, including
  any service-provided secondary hostname. The gateway overwrites/removes the
  client's `X-Niziri-Private-Gateway` header and supplies its own independently
  generated server-side secret. Match API `PRIVATE_PHOTO_GATEWAY_TOKEN` to that
  value. Do not bundle this token into JavaScript or pass it to browser clients.
  Health checks may use `/health/live` or `/health/ready` on the private API.
- API flags: `ENVIRONMENT=staging`, `PRIVATE_PHOTO_BETA=true`,
  `ASYNC_IMAGE_STORAGE_ENABLED=true`, `ACCOUNT_ONLY_BETA=false`,
  `REVENUECAT_BILLING_ENABLED=false`, `ENABLE_DOCS=false`. Use an explicit web
  origin and a test-only JWT and reset-delivery key. Do not use real email by
  default; existing staging transactional-email allowlisting is preserved.
- Run Alembic once against the fresh DB using its migration role. The runtime
  API/analysis/cleanup roles need their normal app grants, not migration rights.
  Run analysis worker as `python -m app.workers.analysis_worker`; run cleanup as
  a scheduled one-shot `python -m app.workers.image_cleanup`; each uses its own
  transient pool. Supply only test DB and scoped R2 settings to image workers;
  no JWT/Redis/Resend/reset secrets are needed there. A worker restart does not
  prove cleanup scheduling or deletion; verify a real one-shot on synthetic data.
- Web flow: sign in; verify `GET /consent`; obtain affirmative test consent
  using `POST /consent` with the server-reported policy version and purpose;
  submit `POST /api/v2/analyses` with a unique request ID and raw base64 bytes;
  poll `GET /api/v2/analyses/{id}` and check authenticated history. Rescan is
  another submission with a new ID. Do not call `POST /analyze`.
- Negative checks: browser without gateway session denied before reachability;
  gateway access without Niziri login denied; upload without consent denied;
  different user cannot read an analysis; declining consent does not upload;
  oversize/invalid bytes rejected. Check private R2 object removal after a
  completed analysis and test expiry cleanup; the bucket lifecycle is a backup,
  not proof of timing.
- This profile excludes self-service account deletion because the old account
  eraser cannot guarantee removal of pending R2 objects. Tear down the entire
  isolated test dataset and test bucket contents after verification. Keep real
  customer uploads and any production deployments out of this branch profile.
