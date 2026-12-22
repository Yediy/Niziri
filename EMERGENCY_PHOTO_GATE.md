# Emergency production photo block candidate

Base: exact previously observed live Git commit
333ff281e727d720478ceca6497ad5a09af20a1f. This candidate is not a
replacement for the full current-policy release candidate. It adds no
schema revision, legal policy acceptance workflow, photo erasure feature
or new billing workflow. It does not modify any live service.

- Production (ENVIRONMENT=production) unconditionally rejects POST
  /analyze and POST /api/v2/analyses, including trailing slash, before
  authentication, body parsing or analysis. This does not depend on
  ASYNC_IMAGE_STORAGE_ENABLED; the historic synchronous route did not
  check that setting. Protected staging can exercise the same barrier
  with ACCOUNT_ONLY_BETA=true. Keep ASYNC_IMAGE_STORAGE_ENABLED=false
  and REVENUECAT_BILLING_ENABLED=false; this candidate is not permission
  to enable anything.
- Retain the already-validated backend requirements pins (PyJWT 2.15.1,
  Pillow 13.0.0, MediaPipe 0.10.15 and single OpenCV distribution), plus
  the existing candidate's Alembic PostgreSQL driver selection fix for
  build compatibility. Pillow remains unresolved for future photo
  processing; no real photos are permitted by this emergency candidate.
  No new database migrations included.
- Verify exact image builds in protected staging, readiness, existing
  account and reset paths, and both malformed-body photo probes before
  any owner-approved production deployment. A private synthetic preview
  is not authorization to change a customer environment.
- Prepare fail-closed ingress/maintenance protection covering both photo
  paths at all reachable API hostnames before any traffic switch.
  If deployment validation fails, do not roll back to the old master
  which can reopen /analyze. Hold traffic or return to a separately
  verified safe image and retest. Do not change or delete actual user
  data or backups to remediate an application rollout.
