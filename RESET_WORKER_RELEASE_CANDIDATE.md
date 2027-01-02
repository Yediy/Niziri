# Password reset delivery: release candidate (2026-12-22)

Scope: candidate code only. No Railway production/staging deployment, real email,
production records, R2 credentials, or billing changes.

## Diagnosis and changes

* Production `password-reset-worker` was offline; latest deployment failed during
  BUILD_IMAGE (deployment `e02bf4cb-01c2-4a56-aca2-46ad9c58446a`). The dated build
  log no longer returned lines, so the precise historical failing package is not
  independently proven by this check.
* The worker consumes only the Postgres reset delivery queue. Use
  `backend/Dockerfile.reset-worker` with `backend/` as build context. It installs only
  pinned pydantic/settings, asyncpg, httpx, cryptography and transitive dependencies.
  It neither installs a vision library nor runs an HTTP server.
* New worker settings validate the minimal inputs and never load API settings or
  share JWT/Redis/R2/billing credentials. The worker has its own bounded DB pool
  and gracefully stops on SIGTERM/SIGINT. It refuses a production no-op email
  provider or unsafe reset URL. A queued, unused token for a now-disabled account
  is skipped and redacted when claimed after the account disable commits.
* No changes to the API's token generation/query format or to the staging
  recipient restriction. No change to Pillow in the API/analysis image.

## Configuration (candidate, not authorization to deploy)

Use private-network Postgres with the established restricted runtime identity
(not superuser). Supply `ENVIRONMENT=production`, `EMAIL_PROVIDER=resend`,
`DATABASE_URL`, `RESEND_API_KEY`, `PASSWORD_RESET_FROM_EMAIL`,
`PASSWORD_RESET_EMAIL_DELIVERY_KEY`, and `PASSWORD_RESET_URL_BASE`.
The API and worker must reference the exact same encryption key and canonical URL.
Do not copy or expose raw secrets. Remove unused service-only JWT, Redis, CORS,
R2 and billing inputs during approved rollout, without disturbing the API.
Use the root directory/context `backend`, Dockerfile path
`Dockerfile.reset-worker`, default CMD; no HTTP health-check path or public
domain, restart policy appropriate to a continuous worker, one replica initially.

OAuth returned environment variable names only; their current values and
reference equality are unverified. The verified public route is
`https://niziri.com/reset-password` (HTTP 200). `https://reset.niziri.com/`
returned 403 and its `/reset-password` returned 404. The public page's current
JS and the private legal candidate's source expect a query `token`, strip it
from browser history immediately after page load, and POST JSON to
`/password/reset` with no-store/no-referrer. This is compatible with the current
API's generated link. The initial HTTP request still contains its query token.
Before public launch, assess URL logging/third-party telemetry and adopt
fragment tokens in staged order if needed: web must first accept both query
and fragment (and strip them), then worker emits fragment tokens only after
end-to-end compatibility is verified. Do not change the deployed URL format
without that validation.

Before production deployment: verify DB/queue schema and role; verify the API
and worker's exact configured provider, reset URL, and delivery-key references;
use a restricted sender key; repeat a bounded, consented real delivery to one
operator test inbox with the production route. Test new password works, old
password fails, token cannot be reused, and no email/link/token in logs.
No public signup-verification email is implemented merely by shipping this
reset-only component. Signup verification is a different workflow; its own
token, outbox and consent/account experience require a separate product
decision. Do not promise that reset emails verify signup.

Independent backup-restore deletion ledger safeguards must be integrated into
this branch's final production release. Stop the worker while restoring,
before exposing the restored data; run approved replay/verification first so
previously deleted accounts and queued jobs cannot reappear. The dedicated
reset image does not by itself establish restore safety.

## Verification and limits

Tested in a fresh Python 3.11 minimal wheel installation plus a full API
test environment with disposable loopback-only PostgreSQL 17.12 and Redis 8.0.2.
Resend requests in integration tests are captured via MockTransport, so no
provider credentials and no real email are used. Existing dedicated
reset/auth/crypto/provider tests: 51 passed. Focused combined worker and new
release tests: 22 passed; actual API signup, generic forgot response,
encrypted payload, provider acceptance/lost response simulation with same
idempotency key, terminal redaction, token extracted only from captured email,
successful new password, single-use token, old password rejection, new
password login, and ineligible queue suppression.

The exact minimized Python 3.11 worker module was also launched as a separate process against restricted-role real PostgreSQL with zero pending jobs, no provider enabled, no API/JWT/Redis/R2/billing configuration. It logged startup and graceful SIGTERM shutdown, exit 0 (`PRIVATE_RESET_WORKER_ENTRYPOINT_PASS`).

Docker daemon not available in this environment; a hosted image build and
actual Resend provider delivery are still required to prove production.
Do not infer provider acceptance from the simulated idempotency behavior.
